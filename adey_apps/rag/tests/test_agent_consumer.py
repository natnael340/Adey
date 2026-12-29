import pytest
from asgiref.sync import async_to_sync
from django.urls import reverse

from adey_apps.rag.handoff import save_message
from adey_apps.rag.models import HumanHandOff, Message
from adey_apps.rag.passes import PassResult
from adey_apps.rag.tests.live import agent_socket, call, customer_socket, subscribe

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def owner(user_with_password):
    return user_with_password


def conversation(chat, session_id):
    Message.objects.create(chat=chat, session_id=session_id, message=f"hello {session_id}", message_type="AI")
    return chat


@pytest.fixture
def owned_chat(chat_factory, owner):
    return conversation(conversation(chat_factory(user=owner), "a"), "b")


def test_one_socket_follows_many_conversations(owned_chat, owner):
    HumanHandOff.objects.create(bot=owned_chat, session_id="b", is_handoff=True)

    async def scenario():
        async with agent_socket(owner) as ws:
            for session_id, is_handoff in (("a", False), ("b", True)):
                frame = await subscribe(ws, owned_chat, session_id)
                assert (frame["type"], frame["bot_slug"], frame["session_id"], frame["is_handoff"]) == (
                    "snapshot", owned_chat.slug, session_id, is_handoff,
                )
                assert [m["message"] for m in frame["messages"]] == [f"hello {session_id}"]
                assert set(frame["messages"][0]) == {"id", "message", "message_type", "created"}
            for session_id in ("a", "b"):
                await call(save_message, owned_chat, session_id, f"to {session_id}", "AGENT")
                frame = await ws.receive_json_from()
                assert (frame["type"], frame["bot_slug"], frame["session_id"]) == ("message", owned_chat.slug, session_id)
                assert (frame["message"]["message"], frame["message"]["message_type"]) == (f"to {session_id}", "AGENT")

    async_to_sync(scenario)()


def test_snapshot_is_the_latest_100_oldest_first(owned_chat, owner):
    Message.objects.bulk_create(
        Message(chat=owned_chat, session_id="a", message=f"m{i}", message_type="AI") for i in range(105)
    )

    async def scenario():
        async with agent_socket(owner) as ws:
            messages = (await subscribe(ws, owned_chat, "a"))["messages"]
            assert (len(messages), messages[0]["message"], messages[-1]["message"]) == (100, "m5", "m104")

    async_to_sync(scenario)()


def test_same_session_on_two_bots_stays_separate(owned_chat, owner, chat_factory):
    other_bot = conversation(chat_factory(user=owner), "a")

    async def scenario():
        async with agent_socket(owner) as ws:
            await subscribe(ws, owned_chat, "a")
            await call(save_message, other_bot, "a", "elsewhere", "HUMAN")
            assert await ws.receive_nothing()

    async_to_sync(scenario)()


def test_unsubscribe_stops_messages(owned_chat, owner):
    async def scenario():
        async with agent_socket(owner) as ws:
            await subscribe(ws, owned_chat, "a")
            await ws.send_json_to({"type": "unsubscribe", "bot_slug": owned_chat.slug, "session_id": "a"})
            assert await ws.receive_nothing()
            await call(save_message, owned_chat, "a", "unseen", "HUMAN")
            assert await ws.receive_nothing()

    async_to_sync(scenario)()


def test_subscribing_twice_delivers_once(owned_chat, owner):
    async def scenario():
        async with agent_socket(owner) as ws:
            await subscribe(ws, owned_chat, "a")
            await subscribe(ws, owned_chat, "a")
            await call(save_message, owned_chat, "a", "once", "HUMAN")
            assert (await ws.receive_json_from())["message"]["message"] == "once"
            assert await ws.receive_nothing()

    async_to_sync(scenario)()


def test_customer_and_ai_messages_are_pushed(owned_chat, owner, settings, mocker):
    settings.FRONTEND_URLS = ["http://localhost:3000"]
    mocker.patch("adey_apps.rag.consumers.has_chat_request_permission", return_value=True)
    mocker.patch("adey_apps.rag.consumers.answer", return_value=PassResult("hello, customer"))

    async def scenario():
        async with agent_socket(owner) as agent, customer_socket(owned_chat, "a") as customer:
            await subscribe(agent, owned_chat, "a")
            await customer.send_json_to({"type": "message", "message": "hi"})
            for expected in (("HUMAN", "hi"), ("AI", "hello, customer")):
                message = (await agent.receive_json_from())["message"]
                assert (message["message_type"], message["message"]) == expected

    async_to_sync(scenario)()


def test_takeover_change_is_pushed(owned_chat, owner, logged_in_client):
    url = reverse("human-handoff-list", args=[owned_chat.slug, "a"])

    async def scenario():
        async with agent_socket(owner) as ws:
            await subscribe(ws, owned_chat, "a")
            await call(logged_in_client.post, url, {"is_handoff": True})
            frames = {frame["type"]: frame for frame in [await ws.receive_json_from(), await ws.receive_json_from()]}
            assert frames["message"]["message"]["message_type"] == "SYSTEM"
            assert frames["handoff"] == {
                "type": "handoff", "bot_slug": owned_chat.slug, "session_id": "a", "is_handoff": True,
            }

    async_to_sync(scenario)()


def test_other_owners_conversation_is_not_found(owner, chat_factory):
    foreign = conversation(chat_factory(), "a")

    async def scenario():
        async with agent_socket(owner) as ws:
            assert await subscribe(ws, foreign, "a") == {
                "type": "not_found", "bot_slug": foreign.slug, "session_id": "a",
            }
            await call(save_message, foreign, "a", "secret", "HUMAN")
            assert await ws.receive_nothing()

    async_to_sync(scenario)()


@pytest.mark.parametrize("first, code", [
    ({"type": "login", "token": "junk"}, 4401),
    ({"type": "login"}, 4401),
    ({"type": "subscribe", "bot_slug": "x", "session_id": "a"}, 4401),
    (None, 4408),
])
def test_socket_is_closed_without_valid_login(first, code, mocker):
    if first is None:
        mocker.patch("adey_apps.rag.consumers.LOGIN_TIMEOUT", 0.1)

    async def scenario():
        async with agent_socket() as ws:
            if first:
                await ws.send_json_to(first)
            assert (await ws.receive_output())["code"] == code

    async_to_sync(scenario)()


def test_login_stops_the_timeout(owner, mocker):
    mocker.patch("adey_apps.rag.consumers.LOGIN_TIMEOUT", 0.3)

    async def scenario():
        async with agent_socket(owner) as ws:
            assert await ws.receive_nothing(timeout=0.6)

    async_to_sync(scenario)()


def test_push_failure_keeps_the_message(owned_chat, mocker):
    mocker.patch("adey_apps.rag.handoff.get_channel_layer", side_effect=OSError)
    assert Message.objects.filter(pk=save_message(owned_chat, "a", "kept", "AI").pk).exists()
