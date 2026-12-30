import logging
from uuid import uuid4
import os

from django.utils import timezone
from django.http import Http404
from django.conf import settings
from django.db.models import Count, Exists, OuterRef
from django.shortcuts import get_object_or_404
from django.db.models import Max
from django.core.exceptions import ValidationError as DjangoValidationError

from rest_framework.viewsets import ModelViewSet, GenericViewSet, ReadOnlyModelViewSet
from rest_framework.views import APIView
from rest_framework.mixins import ListModelMixin, CreateModelMixin, UpdateModelMixin
from rest_framework.generics import ListCreateAPIView, CreateAPIView, RetrieveAPIView, UpdateAPIView, GenericAPIView
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from django_filters import rest_framework as filters

from celery.result import AsyncResult
from celery_progress.backend import Progress

from adey_apps.rag.filters import MessageFilter
from adey_apps.rag.skills.base import SkillRegistry, validate_skill_config
from adey_apps.rag.serializers import (
    ChatSerializer, 
    ChatCreateSerializer, 
    MessageSerializer, 
    ResourceSerializer, 
    ChatBotSerializer,
    MessageAnalyticsSerializer,
    ChatBotAnalyticsSerializer,
    ChatDetailSerializer,
    MessageListSerializer,
    WidgetPreferenceSerializer,
    HumanHandOffSerializer,
    SessionMessageSerializer,
    AgentReplySerializer,
    SkillCatalogSerializer,
    ChatSkillSerializer,
    merge_config,
)
from adey_apps.rag.handoff import is_handed_off, post_to_customer, push_handoff
from adey_apps.rag.mixins import ChatMixin
from adey_apps.rag.db import delete_chat_chunks
from adey_apps.rag.ingest import index_chat
from adey_apps.rag.models import (
    Chat, 
    ChatSkill,
    Resource, 
    Message, 
    MessageTypeChoices, 
    AgentTool, 
    WidgetPreference,
    HumanHandOff,
    PersonRequest,
)
from adey_apps.rag.tasks import get_rag_response
from adey_apps.rag.limits import receive_question
from adey_apps.rag.utils import visitor_session_id
from adey_apps.adey_commons.paginations import StandardResultsSetPagination
from adey_apps.adey_commons.permissions import HasChatBotPermission
from adey_apps.users.serializers import PlanSerializer

logger = logging.getLogger(__name__)


class ChatViewSet(ReadOnlyModelViewSet):
    permission_classes = (IsAuthenticated,)
    lookup_field = "slug"
    lookup_url_kwarg = "slug"

    def get_queryset(self):
        return Chat.objects.filter(user=self.request.user)

    def get_serializer_class(self):
        if self.action  == "list":
            return ChatSerializer
        else:
            return ChatDetailSerializer
    

class ChatCreateAPIView(CreateAPIView):
    serializer_class = ChatCreateSerializer
    permission_classes = (IsAuthenticated,)
    

class ChatUpdateAPIView(UpdateAPIView):
    serializer_class = ChatCreateSerializer
    permission_classes = (IsAuthenticated,)
    lookup_field = "slug"
    lookup_url_kwarg = "slug"

    def get_queryset(self):
        return Chat.objects.filter(user=self.request.user)
    

class ResourceViewSet(ChatMixin, ModelViewSet):
    serializer_class = ResourceSerializer
    permission_classes = (IsAuthenticated, )
    pagination_class = StandardResultsSetPagination
    lookup_field = "slug"
    lookup_url_kwarg="slug"

    def get_queryset(self):
        """
        Filter Resource with chat's slug and chat author.
        """
        return Resource.objects.filter(chat=self.request.chat)
       

class SkillCatalogView(APIView):
    permission_classes = (IsAuthenticated,)

    def get(self, request):
        return Response(SkillCatalogSerializer(SkillRegistry.all().values(), many=True).data)


class ChatSkillViewSet(ChatMixin, ModelViewSet):
    serializer_class = ChatSkillSerializer
    permission_classes = (IsAuthenticated,)
    http_method_names = ["get", "post", "patch", "delete"]
    throttle_scope = "skill_validate"

    def get_throttles(self):
        # POST and PATCH run the skill's live verify() against a third party
        return [ScopedRateThrottle()] if self.request.method in ("POST", "PATCH") else []

    def get_queryset(self):
        return ChatSkill.objects.filter(chat=self.request.chat)

    def perform_create(self, serializer):
        serializer.save(chat=self.request.chat)

    @action(detail=False, methods=["post"], url_path="validate", url_name="validate")
    def validate_new(self, request, *args, **kwargs):
        return self._validate(request.data.get("key", ""), request.data.get("config") or {})

    @action(detail=True, methods=["post"], url_path="validate", url_name="validate-saved")
    def validate_saved(self, request, *args, **kwargs):
        enrollment = self.get_object()
        return self._validate(enrollment.key, merge_config(enrollment.key, enrollment.config, request.data.get("config") or {}))

    def _validate(self, key, config):
        try:
            validate_skill_config(key, config)
        except DjangoValidationError as e:
            return Response({"valid": False, "errors": e.message_dict}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"valid": True})


class MessageListCreateViewSet(ListCreateAPIView):
    serializer_class = MessageSerializer
    permission_classes = (AllowAny,)

    def get_queryset(self):
        chat_id = self.kwargs.get("chat_id")
        user_session_id = self.request.COOKIES.get("user_session_id", "")
        try:
            chat = Chat.objects.get(identifier=chat_id)
            if not user_session_id:
                user_session_id = uuid4().hex
                Message.objects.create(chat=chat, session_id=user_session_id, message="Hello there! We're glad you're here. How may we help you?", message_type=MessageTypeChoices.AI)
            self.kwargs["user_session_id"] = user_session_id
            return  Message.objects.filter(chat=chat, session_id=user_session_id).order_by("created")
        except Chat.DoesNotExist:
            raise Http404
    
    def perform_create(self, serializer):
        chat = get_object_or_404(Chat, identifier=self.kwargs["chat_id"])
        session_id = self.request.COOKIES.get("user_session_id") or uuid4().hex
        serializer.instance, should_answer = receive_question(
            chat, session_id, serializer.validated_data["message"],
            username=serializer.validated_data.get("username", Message.ANONYMOUS),
        )
        self.kwargs["user_session_id"] = session_id
        self.kwargs["task_id"] = None
        if should_answer:
            result = get_rag_response.delay(self.kwargs["chat_id"], session_id, serializer.instance.message)
            self.kwargs["task_id"] = result.task_id

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)

        if not self.request.COOKIES.get("user_session_id", None):
            response.set_cookie("user_session_id", self.kwargs["user_session_id"], max_age=604800)

        return response
    
    def create(self, request, *args, **kwargs):
        response =  super().create(request, *args, **kwargs)

        if response.status_code == status.HTTP_201_CREATED:
            if not self.request.COOKIES.get("user_session_id", None):
                response.set_cookie("user_session_id", self.kwargs["user_session_id"], max_age=604800)
            response.data["task_id"] = self.kwargs["task_id"]

        return response

        


class MessageResponseViewSet(GenericViewSet):
    serializer_class = MessageSerializer
    @action(methods=["GET"], detail=False, url_path="status")
    def get_status(self, *args, **kwargs):
        task_id = kwargs.get("task_id", None)
        info = Progress(AsyncResult(task_id)).get_info()
        if info["complete"] and not info["success"]:
            logger.warning("Message task %s ended with state %s", task_id, info["state"])
            info["result"] = "Sorry, we couldn't answer your message. Please try again later."

        return Response({
            "task_id": task_id,
            "progress": info
        }, status=status.HTTP_200_OK)


class ChatBotApiView(RetrieveAPIView):
    serializer_class = ChatBotSerializer
    permission_classes = (HasChatBotPermission,)
    queryset = Chat.objects.all()
    lookup_field="identifier"
    lookup_url_kwarg="identifier"

    def retrieve(self, request, *args, **kwargs):
        chat = self.get_object()
        query_id = visitor_session_id(request.query_params, {})
        cookie_id = request.COOKIES.get("user_session_id")
        session_id = query_id or cookie_id or uuid4().hex
        context = self.get_serializer_context() | {"session_id": session_id}
        response = Response(self.get_serializer(chat, context=context).data)
        # The cookie is shared across assistants. Only expose widget-owned ids.
        if query_id or not cookie_id:
            response.data["session_id"] = session_id
        if not cookie_id:
            response.set_cookie("user_session_id", session_id, max_age=604800)
        return response


class ChatBotBuildApiView(ChatMixin, APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):
        try:
            index_chat(request.chat)
            request.chat.status = "finished"
            request.chat.save()
        except Chat.DoesNotExist:
            return Response({"success": False, "message": "Chat does not exist."}, status=status.HTTP_404_NOT_FOUND)
        except Exception as e:
            print(e)
            return Response({"success": False, "message": "Server error."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        
        return Response({"success": True}, status=status.HTTP_200_OK)



class ChatBotAnalytics(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):
        user = request.user
        chats = user.chat_set.all()

        messages = Message.objects.filter(chat__in=chats)
        user_messages = messages.filter(message_type=MessageTypeChoices.HUMAN)
        qs = MessageAnalyticsSerializer.setup_eager_loading(user_messages)
        messages_data = MessageAnalyticsSerializer(qs, many=True).data
        chats_data = ChatBotAnalyticsSerializer(chats, many=True).data
        
        return Response({
            "user_plan": PlanSerializer(user.subscription.plan).data,
            "total_messages_count": user_messages.count(),
            "message_statistics": messages_data,
            "chat_statistics": chats_data,
            "total_chat_bots_count": chats.count(),
            "total_chats_count": messages.count(),
            "total_sessions_count": messages.values(
                'session_id'
            ).annotate(count=Count('session_id')).count()
        })

class ChatToolsAddAPIView(ChatMixin, APIView):
    permission_classes = (IsAuthenticated,)

    def post(self, request, *args, **kwargs):
        chat = request.chat
        slug = kwargs.get("slug")

        tool = get_object_or_404(AgentTool, slug=slug)
        if tool not in chat.tools.all():
            chat.tools.add(tool)
            chat.save()
            return Response({"success": True, "message": "Tool added successfully."}, status=status.HTTP_200_OK)
        else:
            return Response({"success": False, "message": "Tool already exists."}, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, *args, **kwargs):
        chat = request.chat
        slug = kwargs.get("slug")

        tool = get_object_or_404(AgentTool, slug=slug)
        chat.tools.remove(tool)
        chat.save()

        if tool.tool_type == AgentTool.ToolTypeChoices.RAG:
            # Avoid bulk_delete to ensure post_delete signals are sent
            for resource in Resource.objects.filter(chat=chat):
                resource.delete()
            delete_chat_chunks(str(chat.identifier))
        
        return Response({"success": True, "message": "Tool removed successfully."}, status=status.HTTP_200_OK)

class WidgetPreferenceViewSet(ReadOnlyModelViewSet):
    serializer_class = WidgetPreferenceSerializer
    permission_classes = (IsAuthenticated,)
    lookup_field = "identifier"
    lookup_url_kwarg = "identifier"

    def get_queryset(self):
        return WidgetPreference.objects.filter(is_public=True)


class ChatPreferenceAPIView(ChatMixin, APIView):
    permission_classes = (IsAuthenticated,)

    def post(self, request, *args, **kwargs):
        chat = request.chat
        identifier = kwargs.get("identifier")
        preference = get_object_or_404(WidgetPreference, identifier=identifier)
        if preference.is_public:
            chat.widget_preference = preference
            chat.save()

            return Response({"success": True, "message": "Widget Preference has been set."}, status=status.HTTP_200_OK)
        else:
            return Response({"success": False, "message": "Preference not found."}, status=status.HTTP_404_NOT_FOUND)


class MessagesViewSet(ListModelMixin, GenericViewSet):
    serializer_class = MessageListSerializer
    permission_classes = (IsAuthenticated,)
    pagination_class = StandardResultsSetPagination
    filter_backends = (filters.DjangoFilterBackend,)
    filterset_class = MessageFilter

    def get_queryset(self):
        user_chats = Chat.objects.filter(user=self.request.user).values_list('id', flat=True)
        latest_per_pair = (
            Message.objects
                .filter(chat_id__in=user_chats)
                .values('chat_id', 'session_id')
                .annotate(last_pk=Max('pk'))
                .values_list('last_pk', flat=True)
        )
        waiting = PersonRequest.objects.filter(chat=OuterRef("chat"), session_id=OuterRef("session_id"))
        return (
            Message.objects.filter(pk__in=latest_per_pair)
            .annotate(waiting=Exists(waiting)).order_by("-created").select_related('chat')
        )
    
    @action(detail=False, methods=["GET"], url_path=r"(?P<bot_slug>[^/.]+)/(?P<session_id>[^/.]+)")
    def message_by_session(self, request, *args, **kwargs):
        bot_slug = kwargs.get("bot_slug")
        session_id = kwargs.get("session_id")

        try:
            chat = Chat.objects.get(slug=bot_slug, user=request.user)
        except Chat.DoesNotExist:
            raise NotFound("Bot not found.")
        
        messages = Message.objects.filter(session_id=session_id, chat=chat).order_by("created")

        queryset = self.filter_queryset(messages)

        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)



class HumanHandOffViewSet(ChatMixin, CreateModelMixin, GenericViewSet):
    serializer_class = HumanHandOffSerializer
    permission_classes = (IsAuthenticated,)


    def create(self, request, *args, **kwargs):
        chat, session_id = request.chat, self.kwargs["session_id"]
        if not Message.objects.filter(chat=chat, session_id=session_id).exists():
            raise NotFound("Conversation not found.")
        was_handed_off = is_handed_off(chat, session_id)
        humanhandoff = HumanHandOff.objects.filter(bot=chat, session_id=session_id).first()

        serializer = self.get_serializer(data=request.data, instance=humanhandoff,)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        is_handoff = serializer.instance.is_handoff
        if is_handoff != was_handed_off:
            notice = "A team member has joined the chat." if is_handoff else f"{chat.assistant_name} is back to help you."
            push_handoff(chat, session_id, is_handoff)
            post_to_customer(chat, session_id, notice, MessageTypeChoices.SYSTEM)
        headers = self.get_success_headers(serializer.data)
        return Response(serializer.data, status=status.HTTP_200_OK, headers=headers)

    @action(detail=False, methods=["POST"])
    def reply(self, request, *args, **kwargs):
        serializer = AgentReplySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        session_id = self.kwargs["session_id"]
        if not is_handed_off(request.chat, session_id):
            return Response(
                {"success": False, "message": "Take over the conversation before replying."},
                status=status.HTTP_409_CONFLICT,
            )
        message = post_to_customer(
            request.chat, session_id, serializer.validated_data["message"], MessageTypeChoices.AGENT
        )
        return Response(SessionMessageSerializer(message).data, status=status.HTTP_201_CREATED)

