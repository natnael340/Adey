from datetime import timedelta

import pytest
from django.utils import timezone

from adey_apps.rag.limits import receive_question
from adey_apps.rag.models import Message


@pytest.mark.django_db
def test_monthly_warnings_across_bots(chat, chat_factory, subscribe_owner, mailoutbox, settings):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    subscribe_owner(chat, 5)
    other = chat_factory(user=chat.user)
    old = Message.objects.create(chat=chat, session_id="a", message_type="HUMAN", message="old")
    last_month = timezone.now().replace(day=1) - timedelta(days=1)
    Message.objects.filter(pk=old.pk).update(created=last_month)
    for _ in range(3):
        assert receive_question(chat, "a", "hello")[1]
    assert not mailoutbox

    assert receive_question(other, "b", "four")[1]
    assert len(mailoutbox) == 1
    assert "4 of 5" in mailoutbox[0].body
    assert receive_question(chat, "a", "five")[1]
    assert len(mailoutbox) == 2
    assert "reached" in mailoutbox[1].subject
    assert not receive_question(chat, "a", "six")[1]
    assert not receive_question(other, "b", "seven")[1]
    assert [mail.to for mail in mailoutbox] == [[chat.user.email], [chat.user.email]]


@pytest.mark.django_db
def test_mail_queue_failure_does_not_interrupt_chat(chat, subscribe_owner, mocker):
    subscribe_owner(chat, 1)
    queue = mocker.patch("adey_apps.rag.limits.send_usage_warning.delay", side_effect=ConnectionError)
    question, allowed = receive_question(chat, "a", "hello")
    queue.assert_called_once_with(chat.user.email, 1, 1)
    assert allowed and question.message == "hello"
    assert not receive_question(chat, "a", "again")[1]


@pytest.mark.django_db
def test_deleting_a_bot_does_not_repeat_monthly_warnings(chat, chat_factory, subscribe_owner, mailoutbox, settings, mocker):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    subscribe_owner(chat, 5)
    other = chat_factory(user=chat.user)
    for bot in (other, other, chat, chat, chat):
        receive_question(bot, "a", "hello")
    assert len(mailoutbox) == 2

    other.delete()
    for _ in range(2):
        assert receive_question(chat, "a", "hello")[1]
    assert len(mailoutbox) == 2

    next_month = timezone.now().replace(day=1) + timedelta(days=32)
    mocker.patch("django.utils.timezone.now", return_value=next_month)
    for _ in range(5):
        receive_question(chat, "a", "hello")
    assert len(mailoutbox) == 4


@pytest.mark.django_db
def test_mid_month_plan_change_warns_for_new_limit(chat, subscribe_owner, mailoutbox, settings):
    from adey_apps.users.models import Plan

    settings.CELERY_TASK_ALWAYS_EAGER = True
    subscribe_owner(chat, 5)
    for _ in range(5):
        receive_question(chat, "a", "hello")
    assert len(mailoutbox) == 2

    subscription = chat.user.subscription
    subscription.plan = Plan.objects.create(
        name="Pro", period=Plan.MONTHLY, max_request_per_month=20,
        max_chatbot=3, max_webapp_per_bot=1, max_user_session=100, price=0,
    )
    subscription.save(update_fields=["plan"])

    for _ in range(15):
        receive_question(chat, "a", "hello")
    assert len(mailoutbox) == 4
    assert "16 of 20" in mailoutbox[2].body
    assert "20 of 20" in mailoutbox[3].body
