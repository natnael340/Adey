import base64
from datetime import timedelta

import hashlib
from Crypto import Random
from Crypto.Cipher import AES

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.timesince import timeuntil
from django.contrib.auth.tokens import PasswordResetTokenGenerator

from adey_apps.users.tokens import account_activation_token



class AESCipher(object):

    def __init__(self):
        self.bs = AES.block_size
        self.key = hashlib.sha256(settings.SECRET_KEY.encode()).digest()

    def encrypt(self, raw):
        raw = self._pad(raw)
        iv = Random.new().read(AES.block_size)
        cipher = AES.new(self.key, AES.MODE_CBC, iv)
        return base64.b64encode(iv + cipher.encrypt(raw.encode()))

    def decrypt(self, enc):
        enc = base64.b64decode(enc)
        iv = enc[:AES.block_size]
        cipher = AES.new(self.key, AES.MODE_CBC, iv)
        return AESCipher._unpad(cipher.decrypt(enc[AES.block_size:])).decode('utf-8')

    def _pad(self, s):
        return s + (self.bs - len(s) % self.bs) * chr(self.bs - len(s) % self.bs)

    @staticmethod
    def _unpad(s):
        return s[:-ord(s[len(s)-1:])]


def link_lifetime() -> str:
    # both links come from PasswordResetTokenGenerator, so PASSWORD_RESET_TIMEOUT bounds them
    now = timezone.now()
    return timeuntil(now + timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT), now)


def send_act_email(to_email: str, url: str) -> None:
    context = {
        "email_verification_url": url,
        "title": "Verify your email",
        "body": "Confirm this is your address to finish setting up your Adey account.",
        "btn_txt": "Verify email",
        "expiry": link_lifetime(),
    }

    email_subject = "Verify Email"
    email_body = render_to_string("email_template.html", context)
    plain_message = render_to_string("email_template.txt", context)
    
    send_mail(
        email_subject,
        plain_message,
        settings.DEFAULT_FROM_EMAIL,
        [
            to_email,
        ],
        html_message=email_body,
    )


def send_pwd_email(to_email: str, url: str) -> None:
    context = {
        "email_verification_url": url,
        "title": "Reset your password",
        "body": "We got a request to reset the password for your Adey account. Choose a new one below.",
        "btn_txt": "Reset password",
        "expiry": link_lifetime(),
    }

    email_subject = "Reset Password"
    email_body = render_to_string("email_template.html", context)
    plain_message = render_to_string("email_template.txt", context)
    send_mail(
        email_subject,
        plain_message,
        settings.DEFAULT_FROM_EMAIL,
        [
            to_email,
        ],
        html_message=email_body,
    )


def send_join_email(to_email: str, url: str, workspace_name: str) -> None:
    team = f"“{workspace_name[:80]}”" if workspace_name else "a team"
    context = {
        "email_verification_url": url,
        "title": "You're invited to join a team on Adey",
        "body": f"You've been invited to join {team} on Adey.",
        "btn_txt": "Join the team",
        "expiry": "7 days",
    }
    send_mail(
        context["title"],
        render_to_string("email_template.txt", context),
        settings.DEFAULT_FROM_EMAIL,
        [to_email],
        html_message=render_to_string("email_template.html", context),
    )


def send_person_email(to_emails: list[str], url: str, body: str) -> None:
    context = {
        "email_verification_url": url,
        "title": "A customer is waiting for a person",
        "body": body,
        "btn_txt": "Open the conversation",
    }
    send_mail(
        context["title"],
        render_to_string("email_template.txt", context),
        settings.DEFAULT_FROM_EMAIL,
        to_emails,
        html_message=render_to_string("email_template.html", context),
    )


def send_email_verification_email(user, request):
    token = account_activation_token.make_token(user)

    token_cipher = AESCipher().encrypt(f"{token}:{user.identifier}").decode("utf-8")
    token_cipher = token_cipher.replace("/", "_")
    relativeUrl = settings.FRONTEND_EMAIL_VERIFICATION_PATH.format(token=token_cipher)

    absoluteUrl = f"{'https' if settings.TLS_ENABLED else 'http'}://{settings.FRONTEND_DOMAIN}{relativeUrl}"
    from adey_apps.users.tasks import send_activation_email as send_mail
    send_mail.delay(user.email, absoluteUrl)


def send_password_reset_email(user, request):
    token_generator = PasswordResetTokenGenerator()
    token = token_generator.make_token(user)

    token_cipher = AESCipher().encrypt(f"{token}:{user.identifier}").decode("utf-8")
    token_cipher = token_cipher.replace("/", "_")
    relativeUrl = settings.FRONTEND_PASSWORD_RESET_PATH.format(token=token_cipher)

    absoluteUrl = f"{'https' if settings.TLS_ENABLED else 'http'}://{settings.FRONTEND_DOMAIN}{relativeUrl}"
    from adey_apps.users.tasks import send_password_reset_email as send_mail
    send_mail.delay(user.email, absoluteUrl)