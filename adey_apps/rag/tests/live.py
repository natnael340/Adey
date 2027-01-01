import asyncio
from contextlib import asynccontextmanager

from asgiref.sync import sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from rest_framework_simplejwt.tokens import AccessToken

from adey.routing import websocket_urlpatterns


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


@asynccontextmanager
async def agent_socket(user=None):
    ws = WebsocketCommunicator(URLRouter(websocket_urlpatterns), "rag/agent/")
    assert (await ws.connect())[0]
    try:
        if user:
            await ws.send_json_to({"type": "login", "token": str(AccessToken.for_user(user))})
            assert await ws.receive_json_from() == {"type": "ready"}
        yield ws
    finally:
        await ws.disconnect()


async def subscribe(ws, chat, session_id):
    await ws.send_json_to({"type": "subscribe", "bot_slug": chat.slug, "session_id": session_id})
    return await ws.receive_json_from()
