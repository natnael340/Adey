from datetime import timedelta

import pytest
from asgiref.sync import async_to_sync
from django.core import mail
from django.urls import reverse
from django.utils.timezone import now

from adey_apps.rag.constants import PERSON_AWAY, PERSON_CONTACT_SAVED, PERSON_REPLY_PREFIX
from adey_apps.rag.models import HumanHandOff, Message, PersonRequest
from adey_apps.rag.person_request import open_request, request_person, save_contact
from adey_apps.rag.tasks import send_person_alert
from adey_apps.rag.tests.live import agent_socket, call
from adey_apps.users.models import Workspace, WorkspaceMember

pytestmark = pytest.mark.django_db

SESSION = "session-1"
AVAILABLE = (
    "I've let the team know, and someone will join this chat as soon as they can. "
    "If you can't wait, leave your email or phone number and they'll contact you."
)
AWAY = "Nobody from the team is available right now. Leave your email or phone number and they'll get back to you."
CONTACT_SAVED = "Thank you. I've passed your contact details to the team, and they'll get back to you."


@pytest.fixture
def owned_chat(chat_factory, user_with_password):
    chat = chat_factory(user=user_with_password, assistant_name="Helen")
    Message.objects.create(chat=chat, session_id=SESSION, message="I need help", message_type="HUMAN")
    return chat


@pytest.fixture
def alert(mocker):
    return mocker.patch("adey_apps.rag.person_request.send_person_alert")


def ask(chat, reason="human_request"):
    return request_person(chat, SESSION, reason)


def toggle(client, chat, on):
    response = client.post(reverse("human-handoff-list", args=[chat.slug, SESSION]), {"is_handoff": on})
    assert response.status_code == 200


@pytest.mark.parametrize("seconds_ago, reply", [(None, AWAY), (30, AVAILABLE), (121, AWAY)])
def test_reply_depends_on_availability(owned_chat, alert, seconds_ago, reply):
    if seconds_ago is not None:
        WorkspaceMember.objects.update(dashboard_seen_at=now() - timedelta(seconds=seconds_ago))
    assert ask(owned_chat) == reply


def test_member_busy_in_another_workspace_is_not_available(owned_chat, alert):
    other = Workspace.objects.create(name="Other")
    other.members.add(owned_chat.user, through_defaults={"dashboard_seen_at": now()})
    assert ask(owned_chat) == AWAY


@pytest.mark.parametrize("reason, prefix", [
    ("human_request", ""),
    ("angry", "I'm sorry this has been frustrating. "),
    ("repeated_failure", "I'm sorry I couldn't help with that. "),
])
def test_reason_sets_the_prefix(owned_chat, alert, reason, prefix):
    assert ask(owned_chat, reason) == prefix + AWAY
    assert open_request(owned_chat, SESSION).reason == reason


def test_asking_again_alerts_once_an_hour(owned_chat, alert):
    ask(owned_chat)
    ask(owned_chat)
    assert alert.delay.call_count == 1
    PersonRequest.objects.update(alerted_at=now() - timedelta(minutes=61))
    ask(owned_chat, "angry")
    assert alert.delay.call_count == 2
    assert open_request(owned_chat, SESSION).reason == "angry"
    ask(owned_chat)
    assert alert.delay.call_count == 2


def test_request_survives_a_broken_broker(owned_chat, alert):
    alert.delay.side_effect = OSError
    assert ask(owned_chat) == AWAY
    assert open_request(owned_chat, SESSION) is not None


def test_no_alert_once_a_person_has_joined(owned_chat, alert):
    HumanHandOff.objects.create(bot=owned_chat, session_id=SESSION, is_handoff=True)
    ask(owned_chat)
    alert.delay.assert_not_called()
    assert open_request(owned_chat, SESSION) is None


def test_contact_is_saved_and_sent(owned_chat, alert):
    ask(owned_chat)
    assert save_contact(owned_chat, SESSION, "call 0911 223344 after 5") == CONTACT_SAVED
    assert open_request(owned_chat, SESSION).contact == "call 0911 223344 after 5"
    assert alert.delay.call_count == 2
    assert ask(owned_chat) == CONTACT_SAVED


def test_takeover_closes_the_request(owned_chat, alert, logged_in_client):
    ask(owned_chat)
    save_contact(owned_chat, SESSION, "sam@example.com")
    toggle(logged_in_client, owned_chat, True)
    assert open_request(owned_chat, SESSION) is None
    toggle(logged_in_client, owned_chat, False)
    ask(owned_chat)
    assert open_request(owned_chat, SESSION).contact == ""


def test_same_session_on_another_bot_is_separate(owned_chat, alert, chat_factory):
    other = chat_factory(user=owned_chat.user)
    ask(owned_chat)
    assert open_request(other, SESSION) is None
    HumanHandOff.objects.create(bot=other, session_id=SESSION, is_handoff=True)
    assert open_request(owned_chat, SESSION) is not None


@pytest.fixture
def outbox(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.FRONTEND_DOMAIN = "app.example.com"
    settings.TLS_ENABLED = True
    return mail


def test_alert_email(owned_chat, alert, outbox):
    ask(owned_chat, "angry")
    Message.objects.create(chat=owned_chat, session_id=SESSION, message="<script>refund</script>", message_type="HUMAN")
    Message.objects.create(chat=owned_chat, session_id=SESSION, message="sam@example.com", message_type="HUMAN")
    save_contact(owned_chat, SESSION, "sam@example.com")
    send_person_alert(open_request(owned_chat, SESSION).pk)

    [message] = outbox.outbox
    html = message.alternatives[0][0]
    link = (
        f"https://app.example.com/dashboard/messages?bot={owned_chat.slug}&session={SESSION}"
        f"&workspace={owned_chat.workspace.identifier}"
    )
    assert message.to == [owned_chat.user.email]
    assert message.subject == "A customer is waiting for a person"
    assert "Helen" in message.body and "upset" in message.body
    assert "<script>refund</script>" in message.body and "sam@example.com" in message.body
    assert f"Open the conversation: {link}" in message.body
    assert link.replace("&", "&amp;") in html
    assert "&lt;script&gt;refund" in html and "<script>" not in html
    assert "ask for this" not in message.body and "ask for this" not in html


def test_alert_goes_to_every_member(owned_chat, alert, outbox, user_factory):
    colleague = user_factory()
    owned_chat.workspace.members.add(colleague)
    ask(owned_chat)
    send_person_alert(open_request(owned_chat, SESSION).pk)
    [message] = outbox.outbox
    assert sorted(message.to) == sorted([owned_chat.user.email, colleague.email])


def test_alert_without_members_sends_nothing(owned_chat, alert, outbox):
    owned_chat.workspace.members.clear()
    ask(owned_chat)
    send_person_alert(open_request(owned_chat, SESSION).pk)
    assert outbox.outbox == []


def test_no_email_when_someone_already_took_over(outbox):
    send_person_alert(12345)
    assert outbox.outbox == []


@pytest.mark.django_db(transaction=True)
def test_owner_socket_gets_waiting_frames(owned_chat, alert, logged_in_client, user_factory):
    frame = {"type": "waiting", "bot_slug": owned_chat.slug, "session_id": SESSION}

    async def scenario():
        async with agent_socket(owned_chat.user) as owner, agent_socket(await call(user_factory)) as stranger:
            await call(ask, owned_chat)
            assert await owner.receive_json_from() == {**frame, "waiting": True}
            await call(toggle, logged_in_client, owned_chat, True)
            assert await owner.receive_json_from() == {**frame, "waiting": False}
            assert await owner.receive_nothing()
            assert await stranger.receive_nothing()

    async_to_sync(scenario)()


@pytest.mark.django_db(transaction=True)
def test_open_dashboard_keeps_the_owner_seen(owned_chat, mocker):
    mocker.patch("adey_apps.rag.consumers.SEEN_INTERVAL", 0.1)

    def seen_at():
        return WorkspaceMember.objects.get(workspace=owned_chat.workspace).dashboard_seen_at

    async def scenario():
        assert await call(seen_at) is None
        async with agent_socket(owned_chat.user) as ws:
            first = await call(seen_at)
            assert first is not None
            assert await ws.receive_nothing(timeout=0.3)
            assert await call(seen_at) > first

    async_to_sync(scenario)()


def test_private_answers_stay_out_of_person_requests_and_alerts(owned_chat, resource_factory, alert, outbox, mocker):
    from types import SimpleNamespace
    from adey_apps.rag.passes import answer

    resource = resource_factory(chat=owned_chat, name="Secret directory")
    Message.objects.create(chat=owned_chat, session_id=SESSION, message="Secret cost", message_type="AI")
    resource.is_internal = True
    resource.save()
    router = mocker.patch("adey_apps.rag.router.TypeSafeClient").return_value.system_one
    router.side_effect = [
        SimpleNamespace(answers={"route": SimpleNamespace(choice=choice, confidence=1)})
        for choice in ("human_request", "contact_details")
    ]
    for question, reply in [("A person please", AWAY), ("sam@example.com", CONTACT_SAVED)]:
        result = answer(owned_chat, SESSION, question)
        assert result.answer == reply and not result.sources
        assert "Secret" not in router.call_args.kwargs["state"]
        request = open_request(owned_chat, SESSION)
        send_person_alert(request.pk)
        email = outbox.outbox[-1]
        assert "Secret" not in email.body + email.alternatives[0][0]
    assert request.contact == "sam@example.com"
    assert request.contact in email.body


def test_replies_follow_the_language(owned_chat, alert):
    owned_chat.reply_languages = ["pl"]
    reply = request_person(owned_chat, SESSION, "angry", language="pl")
    assert reply == PERSON_REPLY_PREFIX["angry"]["pl"] + PERSON_AWAY["pl"]
    assert save_contact(owned_chat, SESSION, "sam@example.com", language="pl") == PERSON_CONTACT_SAVED["pl"]

    Message.objects.filter(chat=owned_chat).update(language="pl")
    assert save_contact(owned_chat, SESSION, "sam@example.com") == PERSON_CONTACT_SAVED["pl"]
