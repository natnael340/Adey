import asyncio
from concurrent.futures import ThreadPoolExecutor

from asgiref.sync import async_to_sync
from channels.consumer import SyncConsumer
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer, JsonWebsocketConsumer
from channels.exceptions import DenyConnection
from django.conf import settings
from django.utils.timezone import now
from rest_framework.exceptions import APIException
from rest_framework_simplejwt.authentication import JWTAuthentication
from adey_apps.rag.passes import PassResult, answer
from adey_apps.rag.models import Chat, Message, MessageTypeChoices
from adey_apps.rag.handoff import agent_group, channel_call, conversation_group, is_handed_off, save_message
from adey_apps.rag.person_request import note_failure, owner_group
from adey_apps.rag.serializers import SessionMessageSerializer
from adey_apps.adey_commons.permissions import has_chat_request_permission
from adey_apps.rag.utils import key_value_to_dict
from adey_apps.users.models import User
import logging

logger = logging.getLogger(__name__)

LOGIN_TIMEOUT = 10
LOGIN_FAILED = 4401
LOGIN_TIMED_OUT = 4408
TRY_AGAIN_LATER = 4013  # autobahn, under Daphne, refuses to send 1013
SNAPSHOT_SIZE = 100
SEEN_INTERVAL = 60


CONVERSATION_STAGE =  {
    "LIST": 1,
    "MESSAGE": 2,
}

class ChatConsumer(JsonWebsocketConsumer):
    # Channels runs every sync consumer on one shared thread, so one customer's AI answer would hold up all the others.
    dispatch = database_sync_to_async(
        vars(SyncConsumer)["dispatch"].func,
        thread_sensitive=False,
        executor=ThreadPoolExecutor(max_workers=20, thread_name_prefix="chat"),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.room_name = None
        self.group = None

    def connect(self):
        headers = dict(self.scope["headers"])
        
        self.chat_id = self.scope["url_route"]["kwargs"]["chat_id"]
        cookie = headers.get(b"cookie", None)
        
        if cookie:
            cookie = key_value_to_dict(cookie.decode("utf-8"))
            if cookie.get("user_session_id"):
                self.session_id = cookie.get("user_session_id")
            else:
                raise DenyConnection("Session ID not set")
        else:
            raise DenyConnection("Unauthorized")

        try:        
            chat = Chat.objects.get(identifier=self.chat_id)
            if not self.check_permission(headers, chat):
                raise DenyConnection("Origin denied.")
            
            self.chat = chat
            self.group = conversation_group(chat, self.session_id)
            async_to_sync(channel_call)("group_add", self.group, self.channel_name)
            initial_message_exists = Message.objects.filter(chat=chat, session_id=self.session_id).exists()

            if not initial_message_exists and self.session_id:
                self.accept()
                save_message(self.chat, self.session_id, chat.intro_text, MessageTypeChoices.AI)
                
                self.send_json({
                    "message_type": MessageTypeChoices.AI,
                    "message": chat.intro_text,
                })
            elif not self.session_id:
                raise DenyConnection("Session ID not set")
            else:
                self.session_id = self.session_id
                
                
                self.accept()        
        except Chat.DoesNotExist:
            raise DenyConnection("Chat with this identifier does not exist.")
    
    def check_permission(self, headers, chat: Chat):
        origin = headers.get(b'origin', b"").decode()
        if origin in settings.FRONTEND_URLS:
            return True
        if origin and not origin.endswith("/"):
            origin += "/"
            
        if origin in settings.FRONTEND_URLS:
            return True
        return origin in chat.allowed_urls


    def disconnect(self, code):
        if self.group:
            async_to_sync(channel_call)("group_discard", self.group, self.channel_name)

    def conversation_message(self, event):
        self.send_json(event["frame"])

    def receive_json(self, content, **kwargs):  
        if content["type"] == "message":
            if is_handed_off(self.chat, self.session_id):
                save_message(self.chat, self.session_id, content["message"], MessageTypeChoices.HUMAN)
                return
            
            if not has_chat_request_permission(self.chat.user):
               self.send_json({
                "type": "error",
                "message": "Request quota limit reached!"
               })
               self.close()
               return

            question = save_message(self.chat, self.session_id, content["message"], MessageTypeChoices.HUMAN)
            try:
                result = answer(self.chat, self.session_id, content["message"], before_id=question.id)
            except Exception as e:
                logger.error(e.__str__())
                result = None
            if is_handed_off(self.chat, self.session_id):
                return
            if result is None or result.refused:
                person_reply = note_failure(question)
                if person_reply:
                    result = PassResult(person_reply)
            if result is None:
                self.send_json({
                    "type": "error",
                    "message": "Server error!",
                })
                return
            save_message(self.chat, self.session_id, result.answer, MessageTypeChoices.AI)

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

    user = None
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
            await self.login(str(content.get("token")))
        elif self.user is None:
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

    async def login(self, token):
        self.login_timer.cancel()
        try:
            self.user = await self.authenticate(token)
        except APIException:
            await self.close(code=LOGIN_FAILED)
            return
        if self.seen_timer is None:
            group = owner_group(self.user.pk)
            self.subscriptions.add(group)
            await channel_call("group_add", group, self.channel_name)
            await self.mark_seen()
            self.seen_timer = asyncio.create_task(self.keep_seen())
        await self.send_json({"type": "ready"})

    async def keep_seen(self):
        while True:
            await asyncio.sleep(SEEN_INTERVAL)
            try:
                await self.mark_seen()
            except Exception:
                logger.exception("could not mark user %s as seen", self.user.pk)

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

    @database_sync_to_async
    def authenticate(self, token):
        auth = JWTAuthentication()
        return auth.get_user(auth.get_validated_token(token))

    @database_sync_to_async
    def mark_seen(self):
        User.objects.filter(pk=self.user.pk).update(dashboard_seen_at=now())

    @database_sync_to_async
    def find_chat(self, bot_slug, session_id):
        return Chat.objects.filter(user=self.user, slug=bot_slug, message__session_id=session_id).first()

    @database_sync_to_async
    def snapshot(self, chat, session_id):
        latest = Message.objects.filter(chat=chat, session_id=session_id).order_by("-id")[:SNAPSHOT_SIZE]
        return {
            "messages": SessionMessageSerializer(reversed(latest), many=True).data,
            "is_handoff": is_handed_off(chat, session_id),
        }
