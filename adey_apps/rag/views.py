from uuid import uuid4

from django.db.models import Count, Exists, OuterRef
from django.shortcuts import get_object_or_404
from django.db.models import Max
from django.core.exceptions import ValidationError as DjangoValidationError

from rest_framework.viewsets import ModelViewSet, GenericViewSet, ReadOnlyModelViewSet
from rest_framework.views import APIView
from rest_framework.mixins import ListModelMixin, CreateModelMixin
from rest_framework.generics import CreateAPIView, RetrieveAPIView, UpdateAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from django_filters import rest_framework as filters

from adey_apps.rag.filters import MessageFilter
from adey_apps.rag.skills.base import SkillRegistry, validate_skill_config
from adey_apps.rag.serializers import (
    ChatSerializer, 
    ChatCreateSerializer, 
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
    WidgetPreference,
    HumanHandOff,
    PersonRequest,
)
from adey_apps.rag.utils import visitor_session_id
from adey_apps.adey_commons.paginations import StandardResultsSetPagination
from adey_apps.adey_commons.permissions import HasChatBotPermission
from adey_apps.users.serializers import PlanSerializer
from adey_apps.users.workspaces import CanChat, CanManageBots, request_workspace


class ChatViewSet(ReadOnlyModelViewSet):
    permission_classes = (IsAuthenticated, CanManageBots)
    lookup_field = "slug"
    lookup_url_kwarg = "slug"

    def get_permissions(self):
        if self.action == "list":  # Messages needs the bots' names and pictures
            return [IsAuthenticated(), (CanChat | CanManageBots)()]
        return super().get_permissions()

    def get_queryset(self):
        return Chat.objects.filter(workspace=request_workspace(self.request))

    def get_serializer_class(self):
        if self.action  == "list":
            return ChatSerializer
        else:
            return ChatDetailSerializer
    

class ChatCreateAPIView(CreateAPIView):
    serializer_class = ChatCreateSerializer
    permission_classes = (IsAuthenticated, CanManageBots)
    

class ChatUpdateAPIView(UpdateAPIView):
    serializer_class = ChatCreateSerializer
    permission_classes = (IsAuthenticated, CanManageBots)
    lookup_field = "slug"
    lookup_url_kwarg = "slug"

    def get_queryset(self):
        return Chat.objects.filter(workspace=request_workspace(self.request))
    

class ResourceViewSet(ChatMixin, ModelViewSet):
    serializer_class = ResourceSerializer
    permission_classes = (IsAuthenticated, CanManageBots)
    pagination_class = StandardResultsSetPagination
    lookup_field = "slug"
    lookup_url_kwarg="slug"

    def get_queryset(self):
        """
        Filter Resource with chat's slug and chat author.
        """
        return Resource.objects.filter(chat=self.request.chat)

    def perform_destroy(self, instance):
        super().perform_destroy(instance)
        # A finished bot offers no rebuild, so nothing else would clear its passages.
        if not instance.chat.resource_set.exists():
            delete_chat_chunks(str(instance.chat.identifier))


class SkillCatalogView(APIView):
    permission_classes = (IsAuthenticated, CanManageBots)

    def get(self, request):
        return Response(SkillCatalogSerializer(SkillRegistry.all().values(), many=True).data)


class ChatSkillViewSet(ChatMixin, ModelViewSet):
    serializer_class = ChatSkillSerializer
    permission_classes = (IsAuthenticated, CanManageBots)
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
    permission_classes = [IsAuthenticated, CanManageBots]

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
    permission_classes = [IsAuthenticated, CanManageBots]

    def get(self, request, *args, **kwargs):
        workspace = request_workspace(request)
        chats = workspace.chat_set.all()

        messages = Message.objects.filter(chat__in=chats)
        user_messages = messages.filter(message_type=MessageTypeChoices.HUMAN)
        qs = MessageAnalyticsSerializer.setup_eager_loading(user_messages)
        messages_data = MessageAnalyticsSerializer(qs, many=True).data
        chats_data = ChatBotAnalyticsSerializer(chats, many=True).data
        
        return Response({
            "user_plan": PlanSerializer(workspace.subscription.plan).data,
            "total_messages_count": user_messages.count(),
            "message_statistics": messages_data,
            "chat_statistics": chats_data,
            "total_chat_bots_count": chats.count(),
            "total_chats_count": messages.count(),
            "total_sessions_count": messages.values(
                'session_id'
            ).annotate(count=Count('session_id')).count()
        })

class WidgetPreferenceViewSet(ReadOnlyModelViewSet):
    serializer_class = WidgetPreferenceSerializer
    permission_classes = (IsAuthenticated, CanManageBots)
    lookup_field = "identifier"
    lookup_url_kwarg = "identifier"

    def get_queryset(self):
        return WidgetPreference.objects.filter(is_public=True)


class ChatPreferenceAPIView(ChatMixin, APIView):
    permission_classes = (IsAuthenticated, CanManageBots)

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
    permission_classes = (IsAuthenticated, CanChat)
    pagination_class = StandardResultsSetPagination
    filter_backends = (filters.DjangoFilterBackend,)
    filterset_class = MessageFilter

    def get_queryset(self):
        user_chats = Chat.objects.filter(workspace=request_workspace(self.request)).values_list('id', flat=True)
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
    
    # Only dashboards from before the live inbox (/rag/agent/) read this; remove it once that release is out.
    @action(detail=False, methods=["GET"], url_path=r"(?P<bot_slug>[^/.]+)/(?P<session_id>[^/.]+)")
    def message_by_session(self, request, *args, **kwargs):
        bot_slug = kwargs.get("bot_slug")
        session_id = kwargs.get("session_id")

        try:
            chat = Chat.objects.get(slug=bot_slug, workspace=request_workspace(request))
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
    permission_classes = (IsAuthenticated, CanChat)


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

