from django.core import mail

from adey_apps.users.utils import send_act_email, send_pwd_email

URL = "https://www.getadey.com/auth/password/reset/abc123"


def test_reset_email_uses_brand_template(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.PASSWORD_RESET_TIMEOUT = 3600

    send_pwd_email("user@example.com", URL)

    message = mail.outbox[0]
    html = message.alternatives[0][0]
    assert message.from_email == settings.DEFAULT_FROM_EMAIL
    assert "Reset your password" in html and URL in html
    assert "The link expires in 1\xa0hour." in html
    assert "print" not in html.lower()
    assert message.body.startswith("Reset your password")
    assert f"Reset password: {URL}" in message.body and "Button" not in message.body
    assert "ask for this" in message.body and "ask for this" in html


def test_verification_email_text(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

    send_act_email("user@example.com", URL)

    assert "Verify your email" in mail.outbox[0].body
