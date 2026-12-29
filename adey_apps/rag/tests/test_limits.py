from datetime import timedelta

import pytest
from django.utils import timezone

from adey_apps.rag.limits import receive_question
from adey_apps.rag.models import Message
from adey_apps.rag.person_request import open_request, request_person
from adey_apps.users.models import Plan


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
    assert len(mailoutbox) == 4
    assert all(mail.to == [chat.user.email] for mail in mailoutbox)
    assert all(mail.subject == "A customer is waiting for a person" for mail in mailoutbox[2:])


@pytest.mark.django_db
def test_mail_queue_failure_does_not_interrupt_chat(chat, subscribe_owner, mocker):
    mocker.patch("adey_apps.rag.person_request.send_person_alert")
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


@pytest.mark.django_db
@pytest.mark.parametrize("old_limit,used,limit", [(100, 30, 20), (5, 7, 5)], ids=["downgrade", "already-over"])
def test_warn_once_when_already_over_limit(chat, subscribe_owner, settings, mailoutbox, mocker, old_limit, used, limit):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    alert = mocker.patch("adey_apps.rag.person_request.send_person_alert")
    subscribe_owner(chat, old_limit)
    Message.objects.bulk_create([
        Message(chat=chat, session_id="a", message_type="HUMAN", message="old") for _ in range(used)
    ])
    if old_limit != limit:
        subscription = chat.user.subscription
        subscription.plan = Plan.objects.create(
            name="Starter", period=Plan.MONTHLY, max_request_per_month=limit,
            max_chatbot=3, max_webapp_per_bot=1, max_user_session=100, price=0,
        )
        subscription.save(update_fields=["plan"])

    for _ in range(2):
        assert not receive_question(chat, "a", "hello")[1]
    assert len(mailoutbox) == 1
    assert "reached" in mailoutbox[0].subject
    alert.delay.assert_called_once_with(open_request(chat, "a").pk)


@pytest.mark.django_db
def test_existing_person_request_survives_limit(chat, subscribe_owner, mocker):
    subscribe_owner(chat, 1)
    mocker.patch("adey_apps.rag.limits.send_usage_warning.delay")
    alert = mocker.patch("adey_apps.rag.person_request.send_person_alert")
    receive_question(chat, "a", "Can I talk to someone?")
    request_person(chat, "a", "human_request")
    request = open_request(chat, "a")

    assert not receive_question(chat, "a", "more")[1]
    assert open_request(chat, "a") == request
    alert.delay.assert_called_once_with(request.pk)
    assert not Message.objects.filter(message_type="SYSTEM").exists()


@pytest.mark.django_db
def test_warn_once_past_early_threshold(chat, subscribe_owner, settings, mailoutbox):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    subscribe_owner(chat, 20)
    Message.objects.bulk_create([
        Message(chat=chat, session_id="a", message_type="HUMAN", message="old") for _ in range(16)
    ])
    for _ in range(2):
        assert receive_question(chat, "a", "hello")[1]
    assert len(mailoutbox) == 1
    assert "17 of 20" in mailoutbox[0].body
