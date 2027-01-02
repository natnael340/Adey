from urllib.parse import urlencode

from celery import shared_task
from django.conf import settings
from django.utils.text import Truncator

from adey_apps.rag.constants import PERSON_ALERT_REASON
from adey_apps.rag.knowledge import build_next
from adey_apps.rag.models import Message, MessageTypeChoices, PersonRequest
from adey_apps.users.utils import send_person_email


@shared_task(queue="knowledge", ignore_result=True, soft_time_limit=20 * 60, time_limit=21 * 60)
def build_documents() -> None:
    # shortcut: first come, first served; share turns between workspaces if one with many documents keeps others waiting
    if build_next():
        build_documents.delay()


@shared_task(autoretry_for=(Exception,), retry_backoff=True, max_retries=5)
def send_person_alert(request_id: int) -> None:
    request = PersonRequest.objects.select_related("chat__workspace").filter(pk=request_id).first()
    if request is None:  # someone took over before the email went out
        return
    chat = request.chat
    emails = list(chat.workspace.members.values_list("email", flat=True))
    if not emails:
        return
    parts = [PERSON_ALERT_REASON[request.reason].format(assistant_name=chat.assistant_name)]
    last = (
        Message.objects.filter(chat=chat, session_id=request.session_id, message_type=MessageTypeChoices.HUMAN)
        .exclude(message=request.contact).order_by("-id").first()
    )
    if last:
        parts.append(f"Their last message: “{Truncator(last.message).chars(500)}”")
    if request.contact:
        parts.append(f"Contact details: “{Truncator(request.contact).chars(500)}”")
    query = urlencode({"bot": chat.slug, "session": request.session_id, "workspace": chat.workspace.identifier})
    scheme = "https" if settings.TLS_ENABLED else "http"
    send_person_email(
        emails, f"{scheme}://{settings.FRONTEND_DOMAIN}/dashboard/messages?{query}", " ".join(parts)
    )
