import pytest
import json
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test.client import BOUNDARY, MULTIPART_CONTENT, encode_multipart
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from adey_apps.rag.constants import PERSON_AWAY
from adey_apps.rag.serializers import ChatCreateSerializer
from adey_apps.rag.models import Chat, HumanHandOff, Message
from adey_apps.rag.person_request import open_request, request_person
from adey_apps.rag.views import ChatUpdateAPIView
from adey_apps.rag.tests.conftest import CHAT_DATA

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

def test_build_endpoint_indexes_chat(chat, logged_in_client, mocker):
    index = mocker.patch("adey_apps.rag.views.index_chat")
    response = logged_in_client.get(reverse("chat-bot-build", args=[chat.slug]))
    assert response.status_code == 200
    index.assert_called_once_with(chat)
    chat.refresh_from_db()
    assert chat.status == "finished"


def _upload(client, chat, content, **data):
    file = SimpleUploadedFile("notes.txt", content)
    return client.post(reverse("resource-list", args=[chat.slug]), {"name": "Notes", "document": file, **data})


def test_upload_that_looks_internal_is_accepted_with_a_warning(chat, logged_in_client):
    response = _upload(logged_in_client, chat, b"For internal use only. Margin 40%.")
    assert response.status_code == 201
    assert response.json()["internal_hint"] == "internal use only"
    assert response.json()["is_internal"] is False
    [listed] = logged_in_client.get(reverse("chat-detail", args=[chat.slug])).json()["resources"]
    assert (listed["is_internal"], listed["internal_hint"]) == (False, "internal use only")


def test_upload_can_be_marked_internal(chat, logged_in_client):
    assert _upload(logged_in_client, chat, b"Margin 40%.", is_internal="true").json()["is_internal"] is True


def test_upload_that_cannot_be_scanned_is_still_accepted(chat, logged_in_client):
    file = SimpleUploadedFile("scan.pdf", b"%PDF-1.4\nbroken")
    response = logged_in_client.post(reverse("resource-list", args=[chat.slug]), {"name": "Scan", "document": file})
    assert response.status_code == 201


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
def test_replacing_the_file_keeps_the_internal_flag_and_rescans(method, internal_resource, logged_in_client):
    version = internal_resource.version
    data = {"name": "Hours", "document": SimpleUploadedFile("n.txt", b"Open 9-5.")}
    response = _edit(logged_in_client, method, internal_resource, data)
    assert response.status_code == 200
    internal_resource.refresh_from_db()
    assert internal_resource.is_internal is True
    assert internal_resource.internal_hint == ""
    assert internal_resource.version != version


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


def test_unclosed_internal_marker_warns_even_when_nothing_public_remains(chat, logged_in_client):
    response = _upload(logged_in_client, chat, b"[internal]Margin 40%")
    assert "unclosed" in response.json()["internal_hint"].lower()


def test_http_limit_returns_notice_without_queueing_ai(chat, client, mocker, subscribe_owner):
    mocker.patch("adey_apps.rag.limits.send_usage_warning.delay")
    alert = mocker.patch("adey_apps.rag.person_request.send_person_alert")
    subscribe_owner(chat, 0)
    queue = mocker.patch("adey_apps.rag.views.get_rag_response.delay")
    queue.return_value.task_id = "unexpected"
    response = client.post(reverse("message-list-create", args=[chat.identifier]), {"message": "hi"})
    assert response.status_code == 201
    assert response.data["task_id"] is None
    assert response.data["sender"] == "SYSTEM"
    alert.delay.assert_called_once_with(open_request(chat, client.cookies["user_session_id"].value).pk)
    queue.assert_not_called()


def test_message_status_hides_provider_error(chat, client, mocker):
    from adey_apps.rag.tasks import get_rag_response

    error = "Error code: 429 - You exceeded your current quota, check your plan and billing details."
    mocker.patch("adey_apps.rag.tasks.answer", side_effect=RuntimeError(error))
    task = get_rag_response.apply(args=(str(chat.identifier), "session", "hello"), throw=False)
    assert task.failed()
    get_rag_response.backend.store_result(task.id, task.result, task.state)

    response = client.get(reverse("message-status-get-status", args=[task.id]))
    assert response.status_code == 200
    progress = response.json()["progress"]
    assert progress["success"] is False
    assert progress["result"] == "Sorry, we couldn't answer your message. Please try again later."
    assert error not in response.content.decode()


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


def test_renaming_a_resource_refreshes_title_warnings(chat, logged_in_client, resource_factory):
    resource = resource_factory(chat=chat, name="FAQ", document_type="TXT",
                                document=ContentFile(b"We run payroll for small firms.", name="f.txt"))
    for name, hint in [("Payroll 2026", "Payroll"), ("FAQ", "")]:
        response = _edit(logged_in_client, "patch", resource, {"name": name})
        assert response.status_code == 200
        assert response.json()["internal_hint"] == hint


def test_over_limit_chat_waits_until_team_takes_over(logged_in_client, user_with_password, chat_factory, subscribe_owner, mocker):
    chat = chat_factory(user=user_with_password)
    subscribe_owner(chat, 0)
    mocker.patch("adey_apps.rag.limits.send_usage_warning.delay")
    alert = mocker.patch("adey_apps.rag.person_request.send_person_alert")
    logged_in_client.cookies["user_session_id"] = "waiting"
    messages = reverse("message-list-create", args=[chat.identifier])
    inbox = reverse("bot-messages-list")

    logged_in_client.post(messages, {"message": "Can I speak to a person?"})
    assert logged_in_client.get(inbox).json()["results"][0]["waiting"]
    takeover = reverse("human-handoff-list", args=[chat.slug, "waiting"])
    assert logged_in_client.post(takeover, {"is_handoff": True}).status_code == 200
    logged_in_client.post(messages, {"message": "hello"})
    assert not logged_in_client.get(inbox).json()["results"][0]["waiting"]
    alert.delay.assert_called_once()
    assert Message.objects.filter(chat=chat, message_type="SYSTEM").count() == 2

    assert logged_in_client.post(takeover, {"is_handoff": False}).status_code == 200
    response = logged_in_client.post(messages, {"message": "another question"})
    assert response.data["message"] == PERSON_AWAY
    assert logged_in_client.get(inbox).json()["results"][0]["waiting"]
    assert alert.delay.call_count == 2
