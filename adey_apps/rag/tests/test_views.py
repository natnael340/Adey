import pytest
import json
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test.client import BOUNDARY, MULTIPART_CONTENT, encode_multipart
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from adey_apps.rag import db as rag_db
from adey_apps.rag.constants import DOCUMENT_ALL_HIDDEN, DOCUMENT_UNREADABLE, PERSON_AWAY, STANDARD_GREETING
from adey_apps.rag.ingest import index_chat
from adey_apps.rag.limits import receive_question
from adey_apps.rag.knowledge import build_next
from adey_apps.rag.models import Chat, HumanHandOff, Message, Resource
from adey_apps.rag.passes import recent_history
from adey_apps.rag.person_request import request_person
from adey_apps.rag.retrieval import hybrid_search
from adey_apps.rag.views import ChatUpdateAPIView
from adey_apps.rag.tests.conftest import CHAT_DATA
from adey_apps.users.models import Plan, Subscription, Workspace

pytestmark = pytest.mark.django_db

CHAT_CREATE_URL_NAME = "chat-create"
CHAT_UPDATE_URL_NAME = "chat-update"



@pytest.fixture
def chat_request(rf, user):
    req = rf.post("/", data=CHAT_DATA)
    req.user = user

    return req


def test_chat_create_view_set_create_chat_instance(logged_in_client ):
    response = logged_in_client.post(reverse(CHAT_CREATE_URL_NAME), data=CHAT_DATA)
    assert response.status_code == 201

    chat = Chat.objects.last()
    assert chat.name == CHAT_DATA["name"]


def test_chat_update_view_set_get_query_set_returns_only_chats_for_the_user(chat_request, user, chat_factory):
    chats = chat_factory.create_batch(3, user=user)
    chat_factory.create_batch(3)
    view = ChatUpdateAPIView()
    view.setup(chat_request)
    assert set(view.get_queryset()) == set(chats)

def test_chat_update_view_set_update_chat_instance(chat, logged_in_client):
    response = logged_in_client.put(
        reverse(CHAT_UPDATE_URL_NAME, args=[chat.slug]), 
        data=json.dumps(CHAT_DATA), 
        content_type="application/json"
    )
    assert response.status_code == 200

    chat.refresh_from_db()
    assert chat.name == CHAT_DATA["name"]
    assert chat.assistant_name == CHAT_DATA["assistant_name"]
    assert chat.business_name == CHAT_DATA["business_name"]
    assert chat.business_description == CHAT_DATA["business_description"]
    assert all(character.name in CHAT_DATA["assistant_characters"] for character in chat.assistant_characters.all())

def test_previous_dashboard_can_still_ask_for_a_build(chat, logged_in_client, resource_factory, wake):
    resource = resource_factory(chat=chat)
    Resource.objects.update(build_status="failed", build_error="Broken.")
    response = logged_in_client.get(reverse("chat-bot-build", args=[chat.slug]))
    assert response.status_code == 200
    resource.refresh_from_db()
    assert (resource.build_status, resource.build_error) == ("waiting", "")
    wake.assert_called_once()
    chat.refresh_from_db()
    assert chat.status == "finished"


def _upload(client, chat, content, **data):
    file = SimpleUploadedFile("notes.txt", content)
    return client.post(reverse("resource-list", args=[chat.slug]), {"name": "Notes", "document": file, **data})


@pytest.fixture(autouse=True)
def wake(mocker):
    return mocker.patch("adey_apps.rag.tasks.build_documents.apply_async")


def test_upload_is_read_in_the_background(chat, logged_in_client, mocker, wake):
    load = mocker.patch("adey_apps.rag.ingest.load_resource")
    response = _upload(logged_in_client, chat, b"Open 9-5.")
    assert response.status_code == 201
    assert (response.json()["build_status"], response.json()["previous_live"]) == ("waiting", False)
    load.assert_not_called()
    wake.assert_called_once()


def test_upload_works_while_the_broker_is_down(chat, logged_in_client, wake):
    wake.side_effect = OSError("no broker")
    assert _upload(logged_in_client, chat, b"Open 9-5.").status_code == 201
    assert Resource.objects.get().build_status == "waiting"


def test_document_that_looks_internal_waits_for_its_owner(pg_vector_db, fake_rag_embeddings, chat, logged_in_client):
    response = _upload(logged_in_client, chat, b"For internal use only. Margin 40%.")
    assert response.status_code == 201
    build_next()
    assert hybrid_search(str(chat.identifier), "margin") == []
    [listed] = logged_in_client.get(reverse("chat-detail", args=[chat.slug])).json()["resources"]
    assert listed["build_status"] == "review"
    response = logged_in_client.post(reverse("resource-build", args=[chat.slug, listed["slug"]]))
    assert response.json()["build_status"] == "waiting"
    build_next()
    assert len(hybrid_search(str(chat.identifier), "margin")) == 1
    [listed] = logged_in_client.get(reverse("chat-detail", args=[chat.slug])).json()["resources"]
    assert (listed["is_internal"], listed["internal_hint"]) == (False, "internal use only")


def test_upload_can_be_marked_internal(chat, logged_in_client):
    assert _upload(logged_in_client, chat, b"Margin 40%.", is_internal="true").json()["is_internal"] is True


def test_documents_keep_their_order_while_they_build(chat, logged_in_client, resource_factory):
    slugs = [resource_factory(chat=chat).slug for _ in range(3)]
    Resource.objects.filter(slug=slugs[0]).update(build_progress=50)
    listed = logged_in_client.get(reverse("chat-detail", args=[chat.slug])).json()["resources"]
    assert [resource["slug"] for resource in listed] == slugs


def test_unreadable_upload_is_accepted_and_fails_in_the_background(chat, logged_in_client):
    file = SimpleUploadedFile("scan.pdf", b"%PDF-1.4\nbroken")
    response = logged_in_client.post(reverse("resource-list", args=[chat.slug]), {"name": "Scan", "document": file})
    assert response.status_code == 201
    build_next()
    [listed] = logged_in_client.get(reverse("chat-detail", args=[chat.slug])).json()["resources"]
    assert (listed["build_status"], listed["build_error"]) == ("failed", DOCUMENT_UNREADABLE)


def test_failed_document_can_be_tried_again_by_its_workspace_only(pg_vector_db, chat, logged_in_client, resource_factory, chat_factory, wake):
    mine, other = resource_factory(chat=chat), resource_factory(chat=chat_factory())
    Resource.objects.update(build_status="failed", build_error="Broken.", build_attempts=3, internal_hint="staff only")
    for resource, code in [(mine, 200), (other, 404)]:
        url = reverse("resource-build", args=[resource.chat.slug, resource.slug])
        assert logged_in_client.post(url).status_code == code
        resource.refresh_from_db()
    assert (mine.build_status, mine.build_error, mine.build_attempts) == ("waiting", "", 0)
    assert not mine.internal_accepted  # the dashboard shows that warning only in review
    assert other.build_status == "failed"
    wake.assert_called_once()


def test_documents_named_in_amharic_get_their_own_address(chat, logged_in_client):
    for name in ("ዋጋ", "ሰዓት"):
        assert _upload(logged_in_client, chat, b"Open 9-5.", name=name).status_code == 201
    assert all(Resource.objects.values_list("slug", flat=True))


@pytest.fixture
def internal_resource(chat, resource_factory):
    return resource_factory(chat=chat, is_internal=True, internal_hint="staff only", document_type="TXT",
                            document=ContentFile(b"Staff only.", name="n.txt"))


def _edit(client, method, resource, data):
    return getattr(client, method)(reverse("resource-detail", args=[resource.chat.slug, resource.slug]),
                                   encode_multipart(BOUNDARY, data), content_type=MULTIPART_CONTENT)


def test_internal_flag_can_be_changed_without_sending_the_file(internal_resource, logged_in_client):
    version = internal_resource.version
    assert _edit(logged_in_client, "patch", internal_resource, {"is_internal": "false"}).status_code == 200
    internal_resource.refresh_from_db()
    assert internal_resource.is_internal is False
    assert internal_resource.version == version


@pytest.mark.parametrize("method", ["patch", "put"])
def test_replacing_the_file_keeps_the_internal_flag(pg_vector_db, method, internal_resource, logged_in_client):
    version = internal_resource.version
    data = {"name": "Hours", "document": SimpleUploadedFile("n.txt", b"Open 9-5.")}
    response = _edit(logged_in_client, method, internal_resource, data)
    assert response.status_code == 200
    internal_resource.refresh_from_db()
    assert internal_resource.is_internal is True
    assert internal_resource.internal_hint == ""
    assert internal_resource.version != version


def test_marking_internal_removes_the_passages(pg_vector_db, fake_rag_embeddings, chat, logged_in_client, resource_factory, wake):
    resource = resource_factory(chat=chat, document_type="TXT", document=ContentFile(b"Margin 40%.", name="f.txt"))
    build_next()
    assert _edit(logged_in_client, "patch", resource, {"is_internal": "true"}).status_code == 200
    resource.refresh_from_db()
    assert (resource.live_version, resource.build_status) == (None, "waiting")
    assert rag_db.stored_chunk_ids(str(chat.identifier), resource.slug) == set()
    wake.reset_mock()
    assert _edit(logged_in_client, "patch", resource, {"is_internal": "false"}).status_code == 200
    wake.assert_called_once()
    build_next()
    assert len(hybrid_search(str(chat.identifier), "margin")) == 1


def test_deleted_text_does_not_return_through_the_conversation(pg_vector_db, chat, logged_in_client, resource_factory):
    resource = resource_factory(chat=chat)
    Message.objects.create(chat=chat, session_id="s", message="Margin is 40%.", message_type="AI")
    assert len(recent_history(chat, "s")) == 1
    assert logged_in_client.delete(reverse("resource-detail", args=[chat.slug, resource.slug])).status_code == 204
    assert recent_history(chat, "s") == []


def test_other_users_cannot_change_the_internal_flag(internal_resource, client, user_factory):
    client.force_login(user_factory())
    assert _edit(client, "patch", internal_resource, {"is_internal": "false"}).status_code in (401, 404)
    internal_resource.refresh_from_db()
    assert internal_resource.is_internal is True


def _skills_url(chat, pk=None, validate=False):
    if pk is None:
        return reverse("chat-skill-validate" if validate else "chat-skill-list", kwargs={"chat_slug": chat.slug})
    return reverse("chat-skill-validate-saved" if validate else "chat-skill-detail",
                   kwargs={"chat_slug": chat.slug, "pk": pk})


@pytest.fixture
def echo_enrollment(chat):
    from adey_apps.rag.models import ChatSkill
    return ChatSkill.objects.create(chat=chat, key="test.echo_key", config={"api_key": "sk-secret-1234"})


def test_catalog_lists_schema(logged_in_client):
    response = logged_in_client.get(reverse("skill-catalog"))
    assert response.status_code == 200
    catalog = {c["key"]: c for c in response.json()}
    assert catalog["clock.now"]["config_schema"] == {}
    assert catalog["clock.now"]["default"] is True
    assert catalog["test.echo_key"]["config_schema"]["properties"]["api_key"]["format"] == "password"


def test_enroll_masks_secret(chat, logged_in_client):
    response = logged_in_client.post(
        _skills_url(chat),
        data=json.dumps({"key": "test.echo_key", "config": {"api_key": "sk-secret-1234"}}),
        content_type="application/json",
    )
    assert response.status_code == 201
    assert response.json()["config"] == {"api_key": "••••1234"}
    assert "sk-secret" not in logged_in_client.get(_skills_url(chat)).content.decode()


def test_patch_without_secret_keeps_it(chat, logged_in_client, echo_enrollment):
    url = _skills_url(chat, echo_enrollment.id)
    assert logged_in_client.patch(url, data=json.dumps({"is_active": False}), content_type="application/json").status_code == 200
    response = logged_in_client.patch(url, data=json.dumps({"config": {"api_key": "••••1234"}}), content_type="application/json")
    assert response.status_code == 200
    echo_enrollment.refresh_from_db()
    assert echo_enrollment.config == {"api_key": "sk-secret-1234"}
    assert echo_enrollment.is_active is False


def test_invalid_config_400(chat, logged_in_client):
    response = logged_in_client.post(
        _skills_url(chat), data=json.dumps({"key": "test.echo_key", "config": {}}), content_type="application/json"
    )
    assert response.status_code == 400
    assert "api_key" in response.json()


def test_verify_failure_400(chat, logged_in_client, mocker):
    from django.core.exceptions import ValidationError
    from adey_apps.rag.tests.skills import EchoKey
    mocker.patch.object(EchoKey, "verify", side_effect=ValidationError({"api_key": "rejected by Calendly"}))
    response = logged_in_client.post(
        _skills_url(chat),
        data=json.dumps({"key": "test.echo_key", "config": {"api_key": "sk-secret-1234"}}),
        content_type="application/json",
    )
    assert response.status_code == 400
    assert "rejected by Calendly" in response.content.decode()


def test_other_users_bot_404(logged_in_client, chat_factory):
    other = chat_factory()
    assert logged_in_client.get(_skills_url(other)).status_code == 404


def test_duplicate_enrollment_400(chat, logged_in_client):
    data = json.dumps({"key": "clock.now"})
    assert logged_in_client.post(_skills_url(chat), data=data, content_type="application/json").status_code == 201
    assert logged_in_client.post(_skills_url(chat), data=data, content_type="application/json").status_code == 400


def test_validate_ok_saves_nothing(chat, logged_in_client):
    from adey_apps.rag.models import ChatSkill
    response = logged_in_client.post(
        _skills_url(chat, validate=True),
        data=json.dumps({"key": "test.echo_key", "config": {"api_key": "sk-secret-1234"}}),
        content_type="application/json",
    )
    assert response.status_code == 200
    assert response.json() == {"valid": True}
    assert ChatSkill.objects.count() == 0


def test_validate_reports_field_errors(chat, logged_in_client, mocker):
    from django.core.exceptions import ValidationError
    from adey_apps.rag.tests.skills import EchoKey
    url = _skills_url(chat, validate=True)
    response = logged_in_client.post(url, data=json.dumps({"key": "test.echo_key", "config": {}}), content_type="application/json")
    assert response.status_code == 400
    assert response.json()["valid"] is False and response.json()["errors"]["api_key"]

    mocker.patch.object(EchoKey, "verify", side_effect=ValidationError({"api_key": "rejected by Calendly"}))
    response = logged_in_client.post(
        url, data=json.dumps({"key": "test.echo_key", "config": {"api_key": "sk-x"}}), content_type="application/json"
    )
    assert response.status_code == 400
    assert response.json()["errors"] == {"api_key": ["rejected by Calendly"]}


def test_validate_saved_uses_stored_secret(chat, logged_in_client, echo_enrollment, mocker):
    from adey_apps.rag.tests.skills import EchoKey
    verify = mocker.patch.object(EchoKey, "verify")
    response = logged_in_client.post(
        _skills_url(chat, echo_enrollment.id, validate=True), data=json.dumps({}), content_type="application/json"
    )
    assert response.status_code == 200
    assert verify.call_args.args[0].api_key.get_secret_value() == "sk-secret-1234"


def test_patch_is_throttled_like_validate(chat, logged_in_client, echo_enrollment):
    url = _skills_url(chat, echo_enrollment.id)
    statuses = [
        logged_in_client.patch(url, data=json.dumps({"is_active": True}), content_type="application/json").status_code
        for _ in range(11)
    ]
    assert statuses == [200] * 10 + [429]
    assert logged_in_client.get(url).status_code == 200


def test_unclosed_internal_marker_is_explained_when_nothing_public_remains(chat, logged_in_client):
    _upload(logged_in_client, chat, b"[internal]Margin 40%")
    build_next()
    resource = Resource.objects.get()
    assert (resource.build_status, resource.build_error) == ("failed", DOCUMENT_ALL_HIDDEN)


SESSION = "0123456789abcdef0123456789abcdef"


@pytest.fixture
def widget_get(client, chat):
    chat.allowed_urls = ["https://shop.example/"]
    chat.save()

    def get(origin="https://shop.example", **params):
        return client.get(reverse("chat-bot", args=[chat.identifier]), params, HTTP_ORIGIN=origin)

    return get


def test_widget_gets_a_session_id_and_the_assistant_settings(widget_get, chat):
    chat.widget_language, chat.widget_position, chat.intro_text = "am", "left", "Welcome"
    chat.save()

    response = widget_get()

    assert response.data["session_id"] == response.cookies["user_session_id"].value
    assert response.data["language"] == "am"
    assert response.data["position"] == "left"
    assert response.data["intro_text"] == "Welcome"


def test_widget_gets_every_greeting_it_may_need(widget_get, chat):
    chat.widget_language, chat.reply_languages, chat.greetings = "pl", ["am"], {"am": "ሰላም ወዳጄ!"}
    chat.save()
    data = widget_get().data
    assert data["languages"] == ["pl", "am"]
    assert data["greetings"] == {"pl": STANDARD_GREETING["pl"], "am": "ሰላም ወዳጄ!", "en": STANDARD_GREETING["en"]}
    assert data["intro_text"] == STANDARD_GREETING["pl"]


def test_widget_session_id_brings_back_the_conversation_without_a_cookie(widget_get, chat):
    Message.objects.create(chat=chat, session_id=SESSION, message="mine", message_type="HUMAN")
    Message.objects.create(chat=chat, session_id="other", message="not mine", message_type="HUMAN")

    response = widget_get(session_id=SESSION)

    assert response.data["session_id"] == SESSION
    assert [m["message"] for m in response.data["messages"]] == ["mine"]


def test_query_session_takes_precedence_over_cookie(widget_get, client):
    client.cookies["user_session_id"] = "from-cookie"
    assert widget_get(session_id=SESSION).data["session_id"] == SESSION


@pytest.mark.parametrize("params", [{}, {"session_id": "../x"}])
def test_cookie_session_loads_history_without_exposing_id(widget_get, client, chat, params):
    Message.objects.create(chat=chat, session_id="from-cookie", message="mine", message_type="HUMAN")
    client.cookies["user_session_id"] = "from-cookie"

    response = widget_get(**params)

    assert "session_id" not in response.data
    assert len(response.data["messages"]) == 1


def test_malformed_session_id_is_replaced(widget_get):
    assert widget_get(session_id="../x").data["session_id"] != "../x"


@pytest.mark.parametrize("origin", ["https://evil.example", ""])
def test_widget_is_refused_on_other_sites(widget_get, origin):
    assert widget_get(origin=origin).status_code == 403


def test_inbox_marks_conversations_waiting_for_a_person(logged_in_client, user_with_password, chat_factory, mocker):
    mocker.patch("adey_apps.rag.person_request.send_person_alert")
    chat, other = chat_factory.create_batch(2, user=user_with_password)
    for i in range(5):
        for bot in (chat, other):
            Message.objects.create(chat=bot, session_id=f"s{i}", message="hi", message_type="HUMAN")

    def waiting():
        rows = logged_in_client.get(reverse("bot-messages-list")).json()["results"]
        return {(row["chat"]["slug"], row["session_id"]) for row in rows if row["waiting"]}

    request_person(chat, "s1", "human_request")
    with CaptureQueriesContext(connection) as queries:
        assert waiting() == {(chat.slug, "s1")}
    assert sum("rag_personrequest" in q["sql"] for q in queries) == 1

    HumanHandOff.objects.create(bot=chat, session_id="s1", is_handoff=True)
    assert waiting() == set()


def test_conversation_messages_can_still_be_listed(logged_in_client, user_with_password, chat_factory):
    chat = chat_factory(user=user_with_password)
    Message.objects.create(chat=chat, session_id="s1", message="hi", message_type="HUMAN")
    response = logged_in_client.get(f"{reverse('bot-messages-list')}{chat.slug}/s1/")
    assert response.status_code == 200
    assert [row["message"] for row in response.json()["results"]] == ["hi"]


def test_renaming_a_resource_rebuilds_it_and_refreshes_title_warnings(
    pg_vector_db, fake_rag_embeddings, chat, logged_in_client, resource_factory
):
    resource = resource_factory(chat=chat, name="FAQ", document_type="TXT",
                                document=ContentFile(b"We run payroll for small firms.", name="f.txt"))
    build_next()
    for name, status, hint, title in [("Payroll 2026", "review", "Payroll", "FAQ"), ("Help", "live", "", "Help")]:
        assert _edit(logged_in_client, "patch", resource, {"name": name}).status_code == 200
        build_next()
        resource.refresh_from_db()
        assert (resource.build_status, resource.internal_hint) == (status, hint)
        assert [c.metadata["title"] for c in hybrid_search(str(chat.identifier), "payroll")] == [title]


def test_over_limit_chat_waits_until_team_takes_over(logged_in_client, user_with_password, chat_factory, subscribe_owner, mocker):
    chat = chat_factory(user=user_with_password)
    subscribe_owner(chat, 0)
    mocker.patch("adey_apps.rag.limits.send_usage_warning.delay")
    alert = mocker.patch("adey_apps.rag.person_request.send_person_alert")
    inbox = reverse("bot-messages-list")

    receive_question(chat, "waiting", "Can I speak to a person?")
    assert logged_in_client.get(inbox).json()["results"][0]["waiting"]
    takeover = reverse("human-handoff-list", args=[chat.slug, "waiting"])
    assert logged_in_client.post(takeover, {"is_handoff": True}).status_code == 200
    receive_question(chat, "waiting", "hello")
    assert not logged_in_client.get(inbox).json()["results"][0]["waiting"]
    alert.delay.assert_called_once()
    assert Message.objects.filter(chat=chat, message_type="SYSTEM").count() == 2

    assert logged_in_client.post(takeover, {"is_handoff": False}).status_code == 200
    notice, should_answer = receive_question(chat, "waiting", "another question")
    assert (notice.message, should_answer) == (PERSON_AWAY["en"], False)
    assert logged_in_client.get(inbox).json()["results"][0]["waiting"]
    assert alert.delay.call_count == 2


def test_deleting_a_document_clears_its_passages(
    pg_vector_db, fake_rag_embeddings, chat, logged_in_client, resource_factory
):
    resources = [
        resource_factory(chat=chat, document_type="TXT", document=ContentFile(b"We open at nine.", name="f.txt"))
        for _ in range(2)
    ]
    index_chat(chat)

    def delete(resource):
        assert logged_in_client.delete(reverse("resource-detail", args=[chat.slug, resource.slug])).status_code == 204
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM rag_chunks WHERE chat_id = %s", [str(chat.identifier)])
            return cursor.fetchone()[0]

    assert [delete(resource) for resource in resources] == [1, 0]


def _bot_in(workspace, name, chat_factory, user):
    chat = chat_factory(user=user, workspace=workspace, slug="support", name=name)
    Message.objects.create(chat=chat, session_id="s", message="hi", message_type="HUMAN")
    plan = Plan.objects.create(name=name, period=Plan.MONTHLY, max_request_per_month=10,
                               max_chatbot=1, max_webapp_per_bot=1, max_user_session=1, price=0)
    Subscription.objects.create(workspace=workspace, plan=plan)
    return workspace


@pytest.fixture
def a(user, chat_factory):
    return _bot_in(user.workspaces.get(), "Bot A", chat_factory, user)


@pytest.fixture
def b(a, user, chat_factory):
    workspace = Workspace.objects.create(name="B")
    workspace.members.add(user)
    return _bot_in(workspace, "Bot B", chat_factory, user)


def in_b(b):
    return {"HTTP_X_WORKSPACE": str(b.identifier)}


def test_lists_show_only_the_named_workspace(logged_in_client, a, b):
    for headers, name in (({}, "Bot A"), (in_b(b), "Bot B")):
        assert [c["name"] for c in logged_in_client.get("/api/v1/rag/chats/", **headers).json()] == [name]
        for query in ("", "?bot_slug=support"):
            rows = logged_in_client.get(f"/api/v1/rag/messages/{query}", **headers).json()["results"]
            assert [r["chat"]["name"] for r in rows] == [name]
        stats = logged_in_client.get("/api/v1/rag/dashboard/", **headers).json()
        assert (stats["total_chat_bots_count"], stats["total_messages_count"]) == (1, 1)
        assert stats["user_plan"]["name"] == name


def test_message_filter_refuses_another_workspaces_bot(logged_in_client, a, chat_factory):
    chat_factory(slug="theirs")
    assert logged_in_client.get("/api/v1/rag/messages/?bot_slug=theirs").status_code == 400


def test_writes_reach_only_the_named_workspace(logged_in_client, a, b):
    response = logged_in_client.patch("/api/v1/rag/chat/support/", {"name": "Renamed", "assistant_characters": []},
                                      content_type="application/json", **in_b(b))
    assert response.status_code == 200
    assert (a.chat_set.get().name, b.chat_set.get().name) == ("Bot A", "Renamed")


def test_new_bot_lands_in_the_named_workspace(logged_in_client, a, b):
    assert logged_in_client.post(reverse(CHAT_CREATE_URL_NAME), data=CHAT_DATA, **in_b(b)).status_code == 201
    assert (a.chat_set.count(), b.chat_set.count()) == (1, 2)


@pytest.fixture
def stranger(a, user_factory, chat_factory):
    other = user_factory()
    return _bot_in(other.workspaces.get(), "Theirs", chat_factory, other)


REFUSED = {"message": "You don't have access to this workspace.", "code": "permission_denied"}


@pytest.mark.parametrize("path", [
    "rag/chats/", "rag/chats/support/", "rag/messages/", "rag/messages/support/s/", "rag/dashboard/",
    "rag/support/resource/", "rag/support/skills/", "user/subscription",
])
def test_strangers_are_refused(logged_in_client, stranger, path):
    response = logged_in_client.get(f"/api/v1/{path}", **in_b(stranger))
    assert (response.status_code, response.json()) == (403, REFUSED)


@pytest.mark.parametrize("path, data", [
    ("rag/support/s/handoff/", {"is_handoff": True}),
    ("rag/chat/", CHAT_DATA),
])
def test_strangers_cannot_write(logged_in_client, stranger, path, data):
    response = logged_in_client.post(f"/api/v1/{path}", data, **in_b(stranger))
    assert (response.status_code, response.json()) == (403, REFUSED)
    assert stranger.chat_set.count() == 1
    assert not HumanHandOff.objects.exists()


def test_subscription_is_the_named_workspaces(logged_in_client, a, b):
    for headers, name in (({}, "Bot A"), (in_b(b), "Bot B")):
        assert logged_in_client.get("/api/v1/user/subscription", **headers).json()["plan"]["name"] == name
