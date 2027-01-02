import pytest
from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from django.urls import reverse
from django.utils.timezone import now
from rest_framework_simplejwt.tokens import AccessToken

from adey_apps.rag.consumers import AgentConsumer
from adey_apps.rag.handoff import save_message
from adey_apps.rag.models import HumanHandOff, Message
from adey_apps.rag.passes import PassResult
from adey_apps.rag.person_request import request_person
from adey_apps.rag.tests.live import agent_socket, call, customer_socket, subscribe
from adey_apps.users.factories import UserFactory
from adey_apps.users.models import Workspace, WorkspaceMember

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


def test_customer_and_ai_messages_are_pushed(owned_chat, owner, settings, mocker, subscribe_owner):
    settings.FRONTEND_URLS = ["http://localhost:3000"]
    subscribe_owner(owned_chat)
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


def test_socket_follows_the_named_workspace(owned_chat, owner, chat_factory, mocker):
    mocker.patch("adey_apps.rag.person_request.send_person_alert")
    second = Workspace.objects.create(name="Second")
    second.members.add(owner)
    twin = chat_factory(user=owner, workspace=second, slug=owned_chat.slug)
    Message.objects.create(chat=twin, session_id="a", message="hello from second", message_type="AI")

    async def scenario():
        async with agent_socket(owner, second) as ws:
            frame = await subscribe(ws, twin, "a")
            assert [m["message"] for m in frame["messages"]] == ["hello from second"]
            await call(request_person, owned_chat, "a", "human_request")
            assert await ws.receive_nothing()
            await call(request_person, twin, "a", "human_request")
            assert (await ws.receive_json_from())["type"] == "waiting"

    async_to_sync(scenario)()


def login_frame(user, workspace):
    return {"type": "login", "token": str(AccessToken.for_user(user)), "workspace": str(workspace.identifier)}


def test_login_to_a_strangers_workspace_is_closed(owner, user_factory):
    frame = login_frame(owner, user_factory().workspaces.get())

    async def scenario():
        async with agent_socket() as ws:
            await ws.send_json_to(frame)
            assert (await ws.receive_output())["code"] == 4401

    async_to_sync(scenario)()


def test_login_needs_chat_access(owned_chat, user_factory):
    staff = user_factory()
    owned_chat.workspace.members.add(staff, through_defaults={"can_chat": False, "can_manage_bots": True})
    frame = login_frame(staff, owned_chat.workspace)

    async def scenario():
        async with agent_socket() as ws:
            await ws.send_json_to(frame)
            assert await ws.receive_output() == {"type": "websocket.close", "code": 4401}

    async_to_sync(scenario)()


def test_second_login_is_refused(owned_chat, owner):
    frame = login_frame(owner, owned_chat.workspace)

    async def scenario():
        async with agent_socket(owner) as ws:
            await ws.send_json_to(frame)
            assert await ws.receive_output() == {"type": "websocket.close", "code": 4401}

    async_to_sync(scenario)()


def test_removed_while_logging_in(owned_chat, owner, mocker):
    # the close must come from the login itself
    mocker.patch("adey_apps.users.signals.disconnect_member")
    mark_seen = vars(AgentConsumer)["mark_seen"].func

    def removed_first(consumer):
        WorkspaceMember.objects.filter(pk=consumer.member.pk).delete()
        return mark_seen(consumer)

    mocker.patch.object(AgentConsumer, "mark_seen", database_sync_to_async(removed_first))
    frame = login_frame(owner, owned_chat.workspace)

    async def scenario():
        async with agent_socket() as ws:
            await ws.send_json_to(frame)
            assert await ws.receive_output() == {"type": "websocket.close", "code": 4403}
            assert await ws.receive_nothing()

    async_to_sync(scenario)()


def test_second_member_sees_the_same_conversation(owned_chat, owner, user_factory):
    colleague = user_factory()
    owned_chat.workspace.members.add(colleague)

    async def scenario():
        async with agent_socket(owner) as first, agent_socket(colleague, owned_chat.workspace) as second:
            for ws in (first, second):
                frame = await subscribe(ws, owned_chat, "a")
                assert [m["message"] for m in frame["messages"]] == ["hello a"]
            await call(save_message, owned_chat, "a", "to both", "HUMAN")
            for ws in (first, second):
                assert (await ws.receive_json_from())["message"]["message"] == "to both"

    async_to_sync(scenario)()


def switch_chats_off(chat, user):
    member = WorkspaceMember.objects.get(workspace=chat.workspace, user=user)
    member.is_admin, member.can_chat, member.can_manage_bots = False, False, True
    member.save()


def change_row(**fields):
    def change(chat, user):
        member = WorkspaceMember.objects.get(workspace=chat.workspace, user=user)
        for name, create in fields.items():
            setattr(member, name, create())
        member.save()
    return change


LEAVING = [
    pytest.param(lambda chat, user: chat.workspace.members.remove(user), id="removed"),
    pytest.param(lambda chat, user: user.delete(), id="deleted"),
    pytest.param(switch_chats_off, id="chats-off"),
]
leaving = pytest.mark.parametrize("leave", LEAVING)
leaving_or_reassigned = pytest.mark.parametrize("leave", [
    *LEAVING,
    # these send no disconnect, so only the checks on the row notice them
    pytest.param(change_row(user=UserFactory), id="row-given-to-someone-else"),
    pytest.param(change_row(workspace=Workspace.objects.create), id="row-moved-to-another-workspace"),
])


@leaving
def test_socket_closes_at_once_when_access_is_lost(owned_chat, owner, leave):
    async def scenario():
        async with agent_socket(owner) as ws:
            await call(leave, owned_chat, owner)
            assert await ws.receive_output(timeout=2) == {"type": "websocket.close", "code": 4403}

    async_to_sync(scenario)()


def test_other_members_stay_connected(owned_chat, owner, user_factory):
    colleague = user_factory()
    workspace = owned_chat.workspace
    workspace.members.add(colleague)

    async def scenario():
        async with agent_socket(owner, workspace) as staying, agent_socket(colleague, workspace) as removed:
            await subscribe(staying, owned_chat, "a")
            await call(workspace.members.remove, colleague)
            assert (await removed.receive_output(timeout=2))["code"] == 4403
            await call(save_message, owned_chat, "a", "still here", "HUMAN")
            assert (await staying.receive_json_from())["message"]["message"] == "still here"

    async_to_sync(scenario)()


@leaving_or_reassigned
def test_someone_who_left_cannot_open_a_conversation(owned_chat, owner, leave, mocker):
    mocker.patch("adey_apps.users.signals.disconnect_member")

    async def scenario():
        async with agent_socket(owner) as ws:
            await call(leave, owned_chat, owner)
            assert (await subscribe(ws, owned_chat, "a"))["type"] == "not_found"

    async_to_sync(scenario)()


@leaving_or_reassigned
def test_socket_of_someone_who_left_is_closed(owned_chat, owner, leave, mocker):
    mocker.patch("adey_apps.users.signals.disconnect_member")
    mocker.patch("adey_apps.rag.consumers.SEEN_INTERVAL", 0.3)
    # login, a heartbeat that fails and must not end the checks, and the one that closes the socket
    mocker.patch("adey_apps.rag.consumers.now", side_effect=[now(), OSError, now()])

    async def scenario():
        async with agent_socket(owner) as ws:
            await subscribe(ws, owned_chat, "a")
            await call(leave, owned_chat, owner)
            assert await ws.receive_output(timeout=2) == {"type": "websocket.close", "code": 4403}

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
