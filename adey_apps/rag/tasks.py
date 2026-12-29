from urllib.parse import urlencode

from celery import shared_task
from django.conf import settings
from django.utils.text import Truncator

from adey_apps.rag.constants import PERSON_ALERT_REASON
from adey_apps.rag.models import Chat, Message, MessageTypeChoices, PersonRequest
from adey_apps.rag.passes import answer
from adey_apps.rag.serializers import MessageSerializer
from adey_apps.users.utils import send_person_email

@shared_task(bind=True)
def get_rag_response(self, chat_id, user_session_id, query) -> str:
    chat = Chat.objects.get(identifier=chat_id)
    response = answer(chat, user_session_id, query).answer
    message = Message.objects.filter(chat=chat, session_id=user_session_id).last()
    message.response = response
    message.save()
    
    return MessageSerializer(instance=message).data


@shared_task(autoretry_for=(Exception,), retry_backoff=True, max_retries=5)
def send_person_alert(request_id: int) -> None:
    request = PersonRequest.objects.select_related("chat__user").filter(pk=request_id).first()
    if request is None:  # someone took over before the email went out
        return
    chat = request.chat
    parts = [PERSON_ALERT_REASON[request.reason].format(assistant_name=chat.assistant_name)]
    last = (
        Message.objects.filter(chat=chat, session_id=request.session_id, message_type=MessageTypeChoices.HUMAN)
        .exclude(message=request.contact).order_by("-id").first()
    )
    if last:
        parts.append(f"Their last message: “{Truncator(last.message).chars(500)}”")
    if request.contact:
        parts.append(f"Contact details: “{Truncator(request.contact).chars(500)}”")
    query = urlencode({"bot": chat.slug, "session": request.session_id})
    scheme = "https" if settings.TLS_ENABLED else "http"
    send_person_email(
        chat.user.email, f"{scheme}://{settings.FRONTEND_DOMAIN}/dashboard/messages?{query}", " ".join(parts)
    )
