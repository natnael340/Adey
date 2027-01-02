import asyncio
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qsl

from asgiref.sync import async_to_sync
from channels.consumer import SyncConsumer
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer, JsonWebsocketConsumer
from channels.exceptions import DenyConnection
from django.utils.timezone import now
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework_simplejwt.authentication import JWTAuthentication
from adey_apps.rag import delivery
from adey_apps.rag.passes import PassResult, answer
from adey_apps.rag.models import Chat, Message, MessageTypeChoices
from adey_apps.rag.handoff import (
    agent_group, channel_call, conversation_group, is_handed_off, member_group, save_message
)
from adey_apps.rag.person_request import note_failure, workspace_group
from adey_apps.rag.serializers import SessionMessageSerializer
from adey_apps.adey_commons.permissions import origin_allowed
from adey_apps.rag.limits import receive_question
from adey_apps.rag.utils import key_value_to_dict, visitor_session_id
from adey_apps.users.models import WorkspaceMember
from adey_apps.users.workspaces import get_membership
import logging

logger = logging.getLogger(__name__)

LOGIN_TIMEOUT = 10
LOGIN_FAILED = 4401
ACCESS_REMOVED = 4403
LOGIN_TIMED_OUT = 4408
TRY_AGAIN_LATER = 4013  # autobahn, under Daphne, refuses to send 1013
SNAPSHOT_SIZE = 100
SEEN_INTERVAL = 60


def storable_text(value):
    return isinstance(value, str) and not re.search(r"[\x00\ud800-\udfff]", value)


class ChatConsumer(JsonWebsocketConsumer):
    # Channels runs every sync consumer on one shared thread, so one customer's AI answer would hold up all the others.
    dispatch = database_sync_to_async(
        vars(SyncConsumer)["dispatch"].func,
        thread_sensitive=False,
        executor=ThreadPoolExecutor(max_workers=20, thread_name_prefix="chat"),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.group = None

    def connect(self):
        headers = dict(self.scope["headers"])
        
        self.chat_id = self.scope["url_route"]["kwargs"]["chat_id"]
        cookie = headers.get(b"cookie", None)
        query = dict(parse_qsl(self.scope.get("query_string", b"").decode()))
        self.resume = query.get("resume") == "1"
        self.session_id = visitor_session_id(
            query,
            key_value_to_dict(cookie.decode("utf-8")) if cookie else {},
        )
        if not self.session_id:
            raise DenyConnection("Session ID not set")

        try:        
            chat = Chat.objects.get(identifier=self.chat_id)
            if not origin_allowed(headers.get(b"origin", b"").decode(), chat):
                raise DenyConnection("Origin denied.")
            
            self.chat = chat
            self.group = conversation_group(chat, self.session_id)
            async_to_sync(channel_call)("group_add", self.group, self.channel_name)
            initial_message_exists = Message.objects.filter(chat=chat, session_id=self.session_id).exists()

            self.accept()
            if not initial_message_exists:
                save_message(self.chat, self.session_id, chat.intro_text, MessageTypeChoices.AI)
                
                self.send_json({
                    "message_type": MessageTypeChoices.AI,
                    "message": chat.intro_text,
                })
        except Chat.DoesNotExist:
            raise DenyConnection("Chat with this identifier does not exist.")
    

    def disconnect(self, code):
        if self.group:
            async_to_sync(channel_call)("group_discard", self.group, self.channel_name)

    def conversation_message(self, event):
        frame = event["frame"].copy()
        if not self.resume:
            frame.pop("id", None)
        self.send_json(frame)

    def receive_json(self, content, **kwargs):  
        if content["type"] == "sync":
            after = content.get("after", 0)
            if isinstance(after, int) and 0 <= after < 2**63:
                self.send_json(delivery.snapshot(self.chat, self.session_id, after))
        elif content["type"] == "message":
            client_id = content.get("client_id")
            if "client_id" in content and (not storable_text(client_id) or not 1 <= len(client_id) <= 64):
                self.send_json({"type": "error", "message": "Invalid message ID."})
                return
            if not storable_text(content.get("message")):
                self.send_json({"type": "error", "message": "Invalid message text.", "client_id": client_id})
                return
            question, should_answer = receive_question(
                self.chat, self.session_id, content["message"], client_id=client_id
            )
            if client_id:
                self.send_json(delivery.receipt(question, content["message"], should_answer))
            if not should_answer:
                return
            try:
                result = answer(self.chat, self.session_id, content["message"], before_id=question.id)
            except Exception as e:
                logger.error(e.__str__())
                result = None
            if is_handed_off(self.chat, self.session_id):
                if question.client_id:
                    self.send_json(delivery.finish(question, handed_off=True))
                return
            if result is None or result.refused:
                person_reply = note_failure(question)
                if person_reply:
                    result = PassResult(person_reply)
            elif question.unanswered:
                Message.objects.filter(pk=question.pk, updated=question.updated).update(unanswered=False)
            if question.client_id:
                self.send_json(delivery.finish(question, result))
                return
            if result is None:
                self.send_json({
                    "type": "error",
                    "message": "Server error!",
                })
                return
            save_message(self.chat, self.session_id, result.answer, MessageTypeChoices.AI, sources=result.sources)

            self.send_json({
                "type": "message",
                "message_type": MessageTypeChoices.AI,
                "message": result.answer,
                "sources": result.sources,
            })
        elif content["type"] == "instruction":
            if content["action"] == "message_seen":
                Message.objects.filter(
                    chat=self.chat, session_id=self.session_id
                ).update(seen=True)


class AgentConsumer(AsyncJsonWebsocketConsumer):
    """One socket per dashboard tab: log in with the first message, then subscribe to conversations."""

    member = None
    seen_timer = None

    async def connect(self):
        self.subscriptions = set()
        await self.accept()
        self.login_timer = asyncio.create_task(self.close_without_login())

    async def disconnect(self, code):
        self.login_timer.cancel()
        if self.seen_timer:
            self.seen_timer.cancel()
        for group in self.subscriptions:
            await channel_call("group_discard", group, self.channel_name)

    async def close_without_login(self):
        await asyncio.sleep(LOGIN_TIMEOUT)
        await self.close(code=LOGIN_TIMED_OUT)

    async def receive_json(self, content, **kwargs):
        action = content.get("type")
        if action == "login":
            await self.login(str(content.get("token")), content.get("workspace"))
        elif self.member is None:
            await self.close(code=LOGIN_FAILED)
        elif action in ("subscribe", "unsubscribe"):
            ref = {"bot_slug": content.get("bot_slug"), "session_id": content.get("session_id")}
            chat = await self.find_chat(**ref)
            if chat is None:
                await self.send_json({"type": "not_found", **ref})
            elif action == "subscribe":
                await self.subscribe(chat, ref)
            else:
                await self.unsubscribe(chat, ref)

    async def login(self, token, workspace):
        if self.member:
            await self.close(code=LOGIN_FAILED)
            return
        self.login_timer.cancel()
        try:
            self.member = await self.authenticate(token, workspace)
        except APIException:
            await self.close(code=LOGIN_FAILED)
            return
        for group in (workspace_group(self.member.workspace_id), member_group(self.member.pk)):
            self.subscriptions.add(group)
            await channel_call("group_add", group, self.channel_name)
        # after joining, so access lost in between is not missed
        if not await self.mark_seen():
            await self.close(code=ACCESS_REMOVED)
            return
        self.seen_timer = asyncio.create_task(self.keep_seen())
        await self.send_json({"type": "ready"})

    async def keep_seen(self):
        while True:
            await asyncio.sleep(SEEN_INTERVAL)
            try:
                if not await self.mark_seen():
                    await self.close(code=ACCESS_REMOVED)
                    return
            except Exception:
                logger.exception("could not mark user %s as seen", self.member.user_id)

    async def subscribe(self, chat, ref):
        group = agent_group(chat, ref["session_id"])
        if group not in self.subscriptions:
            self.subscriptions.add(group)
            if not await channel_call("group_add", group, self.channel_name):
                await self.close(code=TRY_AGAIN_LATER)
                return
        # after joining, so a message saved in between is not missed; the client drops duplicates by id
        await self.send_json({"type": "snapshot", **ref, **await self.snapshot(chat, ref["session_id"])})

    async def unsubscribe(self, chat, ref):
        group = agent_group(chat, ref["session_id"])
        if group in self.subscriptions:
            self.subscriptions.remove(group)
            await channel_call("group_discard", group, self.channel_name)

    async def conversation_message(self, event):
        await self.send_json(event["frame"])

    async def access_removed(self, event):
        await self.close(code=ACCESS_REMOVED)

    @database_sync_to_async
    def authenticate(self, token, workspace):
        auth = JWTAuthentication()
        member = get_membership(auth.get_user(auth.get_validated_token(token)), workspace)
        if not member.can_chat:
            raise PermissionDenied
        return member

    @database_sync_to_async
    def mark_seen(self):
        return WorkspaceMember.objects.filter(
            pk=self.member.pk, user_id=self.member.user_id, workspace_id=self.member.workspace_id, can_chat=True
        ).update(dashboard_seen_at=now())

    @database_sync_to_async
    def find_chat(self, bot_slug, session_id):
        return Chat.objects.filter(
            workspace_id=self.member.workspace_id, workspace__workspacemember=self.member.pk,
            workspace__workspacemember__user_id=self.member.user_id, workspace__workspacemember__can_chat=True,
            slug=bot_slug, message__session_id=session_id,
        ).first()

    @database_sync_to_async
    def snapshot(self, chat, session_id):
        latest = Message.objects.filter(chat=chat, session_id=session_id).order_by("-id")[:SNAPSHOT_SIZE]
        return {
            "messages": SessionMessageSerializer(reversed(latest), many=True).data,
            "is_handoff": is_handed_off(chat, session_id),
        }
