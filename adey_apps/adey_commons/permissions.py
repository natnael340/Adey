from rest_framework.permissions import BasePermission
from urllib.parse import urlparse
from django.conf import settings
from rest_framework.exceptions import PermissionDenied


def origin_allowed(origin: str, chat) -> bool:
    if origin in settings.FRONTEND_URLS:
        return True
    host = urlparse(origin).netloc
    return bool(host) and any(host == urlparse(url).netloc for url in chat.allowed_urls)


class HasChatBotPermission(BasePermission):
    def has_object_permission(self, request, view, obj):
        if origin_allowed(request.headers.get("Origin", ""), obj):
            return True

        raise PermissionDenied("Origin not allowed.")
