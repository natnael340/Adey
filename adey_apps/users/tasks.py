from django.core.mail import send_mail
from celery import shared_task
from celery.utils.log import get_task_logger
from adey_apps.users.utils import send_act_email, send_join_email, send_pwd_email

logger = get_task_logger(__name__)


@shared_task(name="send_activation_email")  # type: ignore
def send_activation_email(to_email: str, url: str) -> None:
    logger.info("Sending activation email")
    send_act_email(to_email, url)


@shared_task(name="send_password_reset_email")  # type: ignore
def send_password_reset_email(to_email: str, url: str) -> None:
    logger.info("Sending Password reset email")
    send_pwd_email(to_email, url)


@shared_task(autoretry_for=(OSError,), retry_backoff=True)
def send_usage_warning(to_email: str, used: int, limit: int) -> None:
    if used >= limit:
        subject = "You've reached your monthly Adey request limit"
        detail = "New questions now go directly to your team. Open Messages to reply."
    else:
        subject = "You're approaching your monthly Adey request limit"
        detail = "Once you reach the limit, new questions will go directly to your team in Messages."
    send_mail(subject, f"You've used {used} of {limit} requests this month. {detail}", None, [to_email])


@shared_task(autoretry_for=(OSError,), retry_backoff=True)
def send_invite_email(to_email: str, url: str, workspace_name: str) -> None:
    send_join_email(to_email, url, workspace_name)
