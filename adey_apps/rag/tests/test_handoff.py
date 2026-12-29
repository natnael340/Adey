import asyncio
from contextlib import asynccontextmanager

import pytest
from asgiref.sync import async_to_sync, sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.urls import reverse

from adey.routing import websocket_urlpatterns
from adey_apps.rag.models import HumanHandOff, Message
from adey_apps.rag.serializers import MessageSerializer

SESSION = "session-1"


@pytest.fixture
def owned_chat(chat_factory, user_with_password):
    chat = chat_factory(user=user_with_password, assistant_name="Helen")
    Message.objects.create(chat=chat, session_id=SESSION, message="Hello", message_type="AI")
    return chat


def toggle(client, chat, on, session_id=SESSION):
    return client.post(reverse("human-handoff-list", args=[chat.slug, session_id]), {"is_handoff": on})


def reply(client, chat, text):
    return client.post(reverse("human-handoff-reply", args=[chat.slug, SESSION]), {"message": text})


async def call(func, *args):
    # A frame arrives while its consumer still holds the test thread; work queued at that moment never runs.
    await asyncio.sleep(0.05)
    return await sync_to_async(func)(*args)


@asynccontextmanager
async def customer_socket(chat, session_id):
    ws = WebsocketCommunicator(
        URLRouter(websocket_urlpatterns),
        f"rag/{chat.identifier}/messages/",
        headers=[(b"cookie", f"user_session_id={session_id}".encode()), (b"origin", b"http://localhost:3000")],
    )
    assert (await ws.connect())[0]
    try:
        yield ws
    finally:
        await ws.disconnect()


@pytest.mark.django_db(transaction=True)
def test_person_takes_over_talks_and_hands_back_live(logged_in_client, owned_chat, settings, mocker):
    settings.FRONTEND_URLS = ["http://localhost:3000"]
    answer = mocker.patch("adey_apps.rag.consumers.answer")

    async def scenario():
        async with customer_socket(owned_chat, SESSION) as ws:
            await call(toggle, logged_in_client, owned_chat, True)
            assert await ws.receive_json_from() == {
                "type": "message", "message_type": "AI", "sender": "SYSTEM",
                "message": "A team member has joined the chat.",
            }
            await call(reply, logged_in_client, owned_chat, "Hi, I'm Sam")
            assert await ws.receive_json_from() == {
                "type": "message", "message_type": "AI", "sender": "AGENT", "message": "Hi, I'm Sam",
            }
            await ws.send_json_to({"type": "message", "message": "hello Sam"})
            assert await ws.receive_nothing()
            await call(toggle, logged_in_client, owned_chat, False)
            assert (await ws.receive_json_from())["message"] == "Helen is back to help you."

    async_to_sync(scenario)()
    answer.assert_not_called()


@pytest.mark.django_db(transaction=True)
def test_other_customers_receive_nothing(logged_in_client, owned_chat, settings):
    settings.FRONTEND_URLS = ["http://localhost:3000"]
    Message.objects.create(chat=owned_chat, session_id="session-2", message="Hello", message_type="AI")
    HumanHandOff.objects.create(bot=owned_chat, session_id=SESSION, is_handoff=True)

    async def scenario():
        async with customer_socket(owned_chat, SESSION) as first, customer_socket(owned_chat, "session-2") as second:
            await call(reply, logged_in_client, owned_chat, "private")
            assert (await first.receive_json_from())["message"] == "private"
            assert await second.receive_nothing()

    async_to_sync(scenario)()


@pytest.mark.django_db
def test_repeated_toggle_posts_one_notice(logged_in_client, owned_chat):
    assert toggle(logged_in_client, owned_chat, True).status_code == 200
    assert toggle(logged_in_client, owned_chat, True).status_code == 200
    assert Message.objects.filter(message_type="SYSTEM").count() == 1


@pytest.mark.django_db
def test_handback_without_takeover_posts_no_notice(logged_in_client, owned_chat):
    assert toggle(logged_in_client, owned_chat, False).status_code == 200
    assert not Message.objects.filter(message_type="SYSTEM").exists()


@pytest.mark.django_db
def test_toggle_unknown_conversation_is_404(logged_in_client, owned_chat):
    assert toggle(logged_in_client, owned_chat, True, session_id="nope").status_code == 404
    assert not HumanHandOff.objects.exists()
    assert not Message.objects.filter(session_id="nope").exists()


@pytest.mark.django_db
def test_reply_requires_takeover(logged_in_client, owned_chat):
    assert reply(logged_in_client, owned_chat, "hi").status_code == 409
    assert not Message.objects.filter(message_type="AGENT").exists()


@pytest.mark.django_db
def test_blank_reply_is_rejected(logged_in_client, owned_chat):
    toggle(logged_in_client, owned_chat, True)
    assert reply(logged_in_client, owned_chat, "  ").status_code == 400


@pytest.mark.django_db
def test_other_owner_cannot_toggle_or_reply(logged_in_client, chat_factory):
    foreign = chat_factory()
    Message.objects.create(chat=foreign, session_id=SESSION, message="Hello", message_type="AI")
    HumanHandOff.objects.create(bot=foreign, session_id=SESSION, is_handoff=True)
    assert toggle(logged_in_client, foreign, False).status_code == 404
    assert reply(logged_in_client, foreign, "hi").status_code == 404
    assert Message.objects.count() == 1


@pytest.mark.django_db
def test_reply_is_saved_when_delivery_fails(logged_in_client, owned_chat, mocker):
    toggle(logged_in_client, owned_chat, True)
    mocker.patch("adey_apps.rag.handoff.get_channel_layer", side_effect=OSError)
    response = reply(logged_in_client, owned_chat, "hi")
    assert response.status_code == 201
    row = Message.objects.get(message_type="AGENT")
    assert response.json()["id"] == row.id
    assert response.json()["message_type"] == "AGENT"


@pytest.mark.django_db
@pytest.mark.parametrize("stored, shown", [("AGENT", "AI"), ("SYSTEM", "AI"), ("AI", "AI"), ("HUMAN", "HUMAN")])
def test_customer_history_marks_the_sender(owned_chat, stored, shown):
    row = Message.objects.create(chat=owned_chat, session_id=SESSION, message="x", message_type=stored)
    data = MessageSerializer(row).data
    assert (data["message_type"], data["sender"]) == (shown, stored)
