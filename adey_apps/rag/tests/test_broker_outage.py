import asyncio
import time

import httpx
import pytest
from asgiref.sync import async_to_sync
from channels.layers import InMemoryChannelLayer, get_channel_layer
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.tokens import AccessToken

from adey.asgi import application
from adey_apps.rag import handoff
from adey_apps.rag.models import HumanHandOff, Message
from adey_apps.rag.passes import PassResult
from adey_apps.rag.tests.live import agent_socket, call, customer_socket, subscribe

pytestmark = pytest.mark.django_db(transaction=True)


class UnreachableLayer(InMemoryChannelLayer):
    """channels-rabbitmq does not raise while the broker is away: calls wait until it is back."""

    def __init__(self):
        super().__init__()
        self.back = asyncio.Event()
        self.cancelled = False
        self.completed = []

    async def _wait(self, name):
        try:
            await self.back.wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        self.completed.append(name)

    async def group_send(self, group, message):
        await self._wait("group_send")

    async def group_add(self, group, channel):
        await self._wait("group_add")

    async def group_discard(self, group, channel):
        await self._wait("group_discard")


@pytest.fixture
def unreachable(mocker):
    layer = UnreachableLayer()
    mocker.patch("adey_apps.rag.handoff.CHANNEL_TIMEOUT", 0.1, create=True)
    mocker.patch("adey_apps.rag.handoff.get_channel_layer", return_value=layer)
    return layer


@pytest.fixture
def owned_chat(chat_factory, user_with_password, settings):
    settings.FRONTEND_URLS = ["http://localhost:3000"]
    chat = chat_factory(user=user_with_password)
    Message.objects.create(chat=chat, session_id="a", message="hello", message_type="AI")
    return chat


def test_reply_returns_and_is_never_cancelled(owned_chat, unreachable):
    async def scenario():
        started = time.monotonic()
        message = await call(handoff.post_to_customer, owned_chat, "a", "hi", "AGENT")
        assert time.monotonic() - started < 1
        assert message.pk
        # cancelling a waiting call breaks channels-rabbitmq for the rest of the process
        assert not unreachable.cancelled
        unreachable.back.set()
        await asyncio.sleep(0.05)
        assert unreachable.completed == ["group_send", "group_send"]

    async_to_sync(scenario)()


def test_customer_can_still_chat(owned_chat, unreachable, mocker):
    mocker.patch("adey_apps.rag.consumers.has_chat_request_permission", return_value=True)
    mocker.patch("adey_apps.rag.consumers.answer", return_value=PassResult("an answer"))

    async def scenario():
        async with customer_socket(owned_chat, "a") as ws:
            await ws.send_json_to({"type": "message", "message": "hi"})
            assert (await ws.receive_json_from())["message"] == "an answer"
        assert not unreachable.cancelled

    async_to_sync(scenario)()


def test_agent_is_told_to_retry(owned_chat, user_with_password, unreachable):
    async def scenario():
        async with agent_socket(user_with_password) as ws:
            await ws.send_json_to({"type": "subscribe", "bot_slug": owned_chat.slug, "session_id": "a"})
            assert (await ws.receive_output())["code"] == 1013
        assert not unreachable.cancelled

    async_to_sync(scenario)()


def test_push_works_in_a_process_without_sockets(owned_chat, user_with_password, mocker):
    def needs_running_loop():
        asyncio.get_running_loop()  # channels-rabbitmq refuses to start outside one
        return get_channel_layer()

    mocker.patch("adey_apps.rag.handoff.get_channel_layer", side_effect=needs_running_loop)

    async def scenario():
        async with agent_socket(user_with_password) as ws:
            await subscribe(ws, owned_chat, "a")
            await call(handoff.save_message, owned_chat, "a", "delivered", "AGENT")
            assert (await ws.receive_json_from())["message"]["message"] == "delivered"

    async_to_sync(scenario)()


def test_slow_login_check_is_not_a_timeout(user_with_password, mocker):
    mocker.patch("adey_apps.rag.consumers.LOGIN_TIMEOUT", 0.2)
    check = JWTAuthentication.get_validated_token

    def slow_check(self, token):
        time.sleep(0.5)
        return check(self, token)

    mocker.patch.object(JWTAuthentication, "get_validated_token", slow_check)

    async def scenario():
        async with agent_socket(user_with_password) as ws:
            assert await ws.receive_nothing()

    async_to_sync(scenario)()


def test_reply_does_not_wait_for_another_customers_answer(owned_chat, mocker):
    Message.objects.create(chat=owned_chat, session_id="b", message="hello", message_type="AI")
    HumanHandOff.objects.create(bot=owned_chat, session_id="b", is_handoff=True)
    mocker.patch("adey_apps.rag.consumers.has_chat_request_permission", return_value=True)

    def slow_answer(*args, **kwargs):
        time.sleep(1.5)
        return PassResult("slow answer")

    mocker.patch("adey_apps.rag.consumers.answer", side_effect=slow_answer)

    async def scenario():
        async with customer_socket(owned_chat, "a") as busy, customer_socket(owned_chat, "b") as waiting:
            await busy.send_json_to({"type": "message", "message": "hard question"})
            await asyncio.sleep(0.2)
            started = time.monotonic()
            await call(handoff.post_to_customer, owned_chat, "b", "hi", "AGENT")
            assert (await waiting.receive_json_from(timeout=3))["message"] == "hi"
            assert time.monotonic() - started < 0.8
            assert (await busy.receive_json_from(timeout=3))["message"] == "slow answer"

    async_to_sync(scenario)()


class LoopBoundLayer(InMemoryChannelLayer):
    """Like channels-rabbitmq, belongs to the event loop it was first used on."""

    def __init__(self):
        super().__init__()
        self.loop = None
        self.sent = []

    async def group_send(self, group, message):
        self.loop = self.loop or asyncio.get_running_loop()
        assert asyncio.get_running_loop() is self.loop, "different event loop"
        self.sent.append(message["frame"]["type"])


def test_pushes_from_http_requests_run_on_the_server_loop(owned_chat, user_with_password, mocker):
    layer = LoopBoundLayer()
    mocker.patch("adey_apps.rag.handoff.get_channel_layer", return_value=layer)
    headers = {"Authorization": f"Bearer {AccessToken.for_user(user_with_password)}"}
    url = f"/api/v1/rag/{owned_chat.slug}/a/handoff/"

    async def scenario():
        # the real application: its sync middleware gives every request a loop of its own
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://test") as client:
            assert (await client.post(url, json={"is_handoff": True}, headers=headers)).status_code == 200
            assert (await client.post(url + "reply/", json={"message": "hi"}, headers=headers)).status_code == 201
        assert layer.loop is asyncio.get_running_loop()
        assert layer.sent == ["handoff", "message", "message", "message", "message"]

    async_to_sync(scenario)()
