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
    queue = mocker.patch("celery.app.task.Task.delay", side_effect=ConnectionError)
    question, allowed = receive_question(chat, "a", "hello")
    queue.assert_called_once()
    assert allowed and question.message == "hello"
    assert not receive_question(chat, "a", "again")[1]
