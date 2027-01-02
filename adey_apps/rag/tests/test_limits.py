from datetime import timedelta
from time import perf_counter

import pytest
from django.utils import timezone

from adey_apps.rag.constants import PERSON_AVAILABLE, PERSON_AWAY, PERSON_CONTACT_SAVED
from adey_apps.rag.limits import contact_key, receive_question
from adey_apps.rag.models import Chat, Message
from adey_apps.rag.person_request import open_request, request_person
from adey_apps.users.models import Plan, Subscription, Workspace, WorkspaceMember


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
def test_usage_is_counted_per_workspace(chat, chat_factory, subscribe_owner, mailoutbox, settings):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    subscribe_owner(chat, 1)
    second = Workspace.objects.create(name="Second")
    second.members.add(chat.user)
    Subscription.objects.create(workspace=second, plan=chat.workspace.subscription.plan)
    chat_b = chat_factory(user=chat.user, workspace=second)

    assert receive_question(chat, "a", "one")[1]
    assert not receive_question(chat, "a", "two")[1]
    assert receive_question(chat_b, "a", "one")[1]
    assert not receive_question(chat_b, "a", "two")[1]


@pytest.mark.django_db
def test_every_member_is_warned(chat, user_factory, subscribe_owner, mocker):
    subscribe_owner(chat, 1)
    colleague = user_factory()
    chat.workspace.members.add(colleague)
    queue = mocker.patch("adey_apps.rag.limits.send_usage_warning.delay")
    receive_question(chat, "a", "hello")
    assert queue.call_count == 2
    queue.assert_has_calls([mocker.call(chat.user.email, 1, 1), mocker.call(colleague.email, 1, 1)], any_order=True)


@pytest.mark.django_db
def test_chat_goes_on_after_the_owner_is_deleted(chat, subscribe_owner, mailoutbox, settings):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    subscribe_owner(chat, 1)
    chat.user.delete()
    chat = Chat.objects.get(pk=chat.pk)
    assert receive_question(chat, "a", "one")[1]
    assert not receive_question(chat, "a", "two")[1]
    assert open_request(chat, "a")
    assert not mailoutbox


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
    reply = request_person(chat, "a", "repeated_failure")
    Message.objects.create(chat=chat, session_id="a", message_type="AI", message=reply)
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


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("person_first", [True, False])
@pytest.mark.parametrize("online,contact", [(False, "Email sam@example.com please"), (True, "Call +251 911 223344")])
def test_contact_over_limit(chat, subscribe_owner, settings, mailoutbox, mocker, person_first, online, contact):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    mocker.patch("adey_apps.rag.limits.send_usage_warning.delay")
    subscribe_owner(chat, int(person_first))
    if online:
        WorkspaceMember.objects.filter(workspace=chat.workspace).update(dashboard_seen_at=timezone.now())
    first, allowed = receive_question(chat, "a", "Can I talk to someone?")
    assert allowed == person_first
    if person_first:
        reply = request_person(chat, "a", "human_request")
        first = Message.objects.create(chat=chat, session_id="a", message_type="AI", message=reply)
    assert first.message == (PERSON_AVAILABLE["en"] if online else PERSON_AWAY["en"])

    receive_question(chat, "a", "My order number is 10482213")
    assert not open_request(chat, "a").contact
    notice, allowed = receive_question(chat, "a", contact)
    assert not allowed and notice.message == PERSON_CONTACT_SAVED["en"]
    assert open_request(chat, "a").contact == contact
    assert len(mailoutbox) == 2
    assert mailoutbox[-1].to == [chat.user.email]
    assert contact in mailoutbox[-1].body
    receive_question(chat, "a", "thanks")
    assert len(mailoutbox) == 2
    assert Message.objects.filter(message=PERSON_CONTACT_SAVED["en"]).count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize("new_month", [False, True])
def test_limit_after_ordinary_answer_with_open_request(chat, subscribe_owner, mocker, new_month):
    subscribe_owner(chat, 1)
    mocker.patch("adey_apps.rag.limits.send_usage_warning.delay")
    alert = mocker.patch("adey_apps.rag.person_request.send_person_alert")
    reply = request_person(chat, "a", "human_request")
    Message.objects.create(chat=chat, session_id="a", message_type="AI", message=reply)
    if new_month:
        next_month = timezone.now().replace(day=1) + timedelta(days=32)
        mocker.patch("django.utils.timezone.now", return_value=next_month)
        mocker.patch("adey_apps.rag.person_request.now", return_value=next_month)
    assert receive_question(chat, "a", "Hours?")[1]
    Message.objects.create(chat=chat, session_id="a", message_type="AI", message="Nine to five.")
    notice, allowed = receive_question(chat, "a", "And tomorrow?")
    assert not allowed and notice.message == PERSON_AWAY["en"]
    receive_question(chat, "a", "Can I talk to a person?")
    assert Message.objects.filter(message_type="SYSTEM").count() == 1
    assert alert.delay.call_count == (2 if new_month else 1)


@pytest.mark.django_db
def test_contact_in_first_blocked_message(chat, subscribe_owner, settings, mailoutbox, mocker):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    mocker.patch("adey_apps.rag.limits.send_usage_warning.delay")
    subscribe_owner(chat, 0)
    notice, _ = receive_question(chat, "a", "Call me on 0911 223344")
    assert notice.message == PERSON_CONTACT_SAVED["en"]
    assert open_request(chat, "a").contact == "Call me on 0911 223344"
    assert len(mailoutbox) == 1
    assert "0911 223344" in mailoutbox[0].body


def test_contact_detection_is_bounded():
    start = perf_counter()
    for text in ("order" + " " * 5000 + "x", "9" * 100_000, "1 " * 50_000):
        assert not contact_key(text)
    assert perf_counter() - start < 0.5


@pytest.mark.parametrize("text", [
    "ticket 10482213", "booking reference 88231045", "order id 1048221300",
    "order AB-10482213", "tracking: 0911223344", "SKU 4006381333931",
    "10482213", "it costs 1500000", "on 2026-12-29", "I booked 2026-12-29 to 2026-12-31",
    "4111 1111 1111 1111", "card 4111-1111-1111-1111", "reference 123456789",
])
def test_numbers_that_are_not_contacts(text):
    assert not contact_key(text)


@pytest.mark.parametrize("text,key", [
    ("Call me after 5 on 0911223344", "0911223344"),
    ("I have 2 questions, my number is 0911223344", "0911223344"),
    ("Room 12, +251 911 223344", "251911223344"),
    ("+49 1512 34567890", "49151234567890"),
    ("0044 7700 900123", "447700900123"),
    ("00251911223344", "251911223344"),
    ("About my order: +251 911 223344", "251911223344"),
])
def test_phone_numbers_in_ordinary_messages(text, key):
    assert contact_key(text) == key


@pytest.mark.django_db(transaction=True)
def test_over_limit_contact_correction(chat, subscribe_owner, settings, mailoutbox, mocker):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    mocker.patch("adey_apps.rag.limits.send_usage_warning.delay")
    subscribe_owner(chat, 0)
    receive_question(chat, "a", "Ticket 10482213")
    assert not open_request(chat, "a").contact
    for count, (contact, repeat) in enumerate([
        ("sam@exmaple.com", "sam@exmaple.com"),
        ("Sorry, sam@example.com", "sam@example.com"),
        ("Call +251\u00a0911\u2011223\u2011344", "+251 911-223-344"),
    ], start=1):
        notice, _ = receive_question(chat, "a", contact)
        assert notice.message == PERSON_CONTACT_SAVED["en"]
        assert contact in mailoutbox[-1].body
        receive_question(chat, "a", repeat)
        assert open_request(chat, "a").contact == contact
        assert len(mailoutbox) == count + 1
        assert Message.objects.filter(message=PERSON_CONTACT_SAVED["en"]).count() == count


@pytest.mark.django_db(transaction=True)
def test_correction_is_committed_before_alert(chat, subscribe_owner, mocker):
    from django.db import connection

    mocker.patch("adey_apps.rag.limits.send_usage_warning.delay")
    alert = mocker.patch("adey_apps.rag.person_request.send_person_alert")
    subscribe_owner(chat, 0)
    receive_question(chat, "a", "sam@exmaple.com")
    committed = []
    alert.delay.side_effect = lambda pk: committed.append(connection.get_autocommit())
    receive_question(chat, "a", "sam@example.com")
    assert committed == [True]


@pytest.mark.django_db
def test_polish_customer_over_the_limit_gets_one_polish_notice(chat, subscribe_owner, mocker):
    mocker.patch("adey_apps.rag.person_request.send_person_alert")
    subscribe_owner(chat, limit=0)
    chat.reply_languages = ["pl"]
    chat.save()
    Message.objects.create(chat=chat, session_id="a", message="ile?", message_type="HUMAN", language="pl")
    for text in ("halo?", "jest tam ktoś?"):
        receive_question(chat, "a", text)
    notices = Message.objects.filter(chat=chat, message_type="SYSTEM")
    assert [n.message for n in notices] == [PERSON_AWAY["pl"]]
