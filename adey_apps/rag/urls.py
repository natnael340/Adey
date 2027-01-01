from django.urls import path, re_path
from rest_framework import routers
from adey_apps.rag.views import (
    ChatViewSet, 
    ResourceViewSet, 
    ChatCreateAPIView,
    ChatUpdateAPIView,
    ChatBotApiView,
    ChatBotBuildApiView,
    ChatBotAnalytics,
    WidgetPreferenceViewSet,
    ChatPreferenceAPIView,
    MessagesViewSet,
    HumanHandOffViewSet,
    SkillCatalogView,
    ChatSkillViewSet,
)

router = routers.DefaultRouter()

urlpatterns = [
    path("skills/", SkillCatalogView.as_view(), name="skill-catalog"),
    path("chat/", ChatCreateAPIView.as_view(), name="chat-create"),
    path("chat/<slug:slug>/", ChatUpdateAPIView.as_view(), name="chat-update"),
    path("chat/<slug:chat_slug>/build", ChatBotBuildApiView.as_view(), name="chat-bot-build"),
    re_path(r"^chat_bot/(?P<identifier>[0-9a-f-]+)/$", ChatBotApiView.as_view(), name="chat-bot"),
    path("dashboard/", ChatBotAnalytics.as_view(), name="dashboard"),
    path("chat/<slug:chat_slug>/preference/<str:identifier>/", ChatPreferenceAPIView.as_view(), name="chat-preference-add"),
]

router.register("chats", ChatViewSet, "chat")
router.register("messages", MessagesViewSet, "bot-messages")
router.register(r"(?P<chat_slug>[-\w]+)/(?P<session_id>[-\w]+)/handoff", HumanHandOffViewSet, "human-handoff")
router.register(r"(?P<chat_slug>[-\w]+)/resource", ResourceViewSet, "resource")
router.register(r"(?P<chat_slug>[-\w]+)/skills", ChatSkillViewSet, "chat-skill")
router.register(r"widget/preferences", WidgetPreferenceViewSet, "widget-preference")

urlpatterns += router.urls
