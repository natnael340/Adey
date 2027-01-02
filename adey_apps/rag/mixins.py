from django.shortcuts import get_object_or_404

from rest_framework.viewsets import GenericViewSet
from rest_framework.request import Request
from adey_apps.rag.models import Chat
from adey_apps.users.workspaces import request_workspace


class ChatMixin:
    def initial(self:GenericViewSet, request: Request, *args, **kwargs) -> None:
        """
        Add the chat object to the request.
        """
        # not initialize_request: DRF runs that outside its error handling, so a refusal would be a 500
        super().initial(request, *args, **kwargs)
        request.chat = self.resolve_chat_or_404(request)
    
    def resolve_chat_or_404(self:GenericViewSet, request:Request) -> Chat:
        """
        Resolve the chat object from the request.
        """
        chat = get_object_or_404(Chat, slug=self.kwargs.get("chat_slug"), workspace=request_workspace(request))
        
        return chat