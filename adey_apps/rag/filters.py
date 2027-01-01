from django_filters import rest_framework as filters
from adey_apps.rag.models import Message, Chat
from adey_apps.users.workspaces import request_workspace


class MessageFilter(filters.FilterSet):
    """
    FilterSet for Message model to filter messages by chat slug and date range.
    """
    bot_slug = filters.ModelChoiceFilter(
        field_name="chat__slug", to_field_name="slug",
        # slugs repeat across workspaces
        queryset=lambda request: Chat.objects.filter(workspace=request_workspace(request)),
    )

    class Meta:
        model = Message
        fields = ["bot_slug"]