import pytest
from asgiref.sync import async_to_sync
from channels.exceptions import DenyConnection
from channels.layers import InMemoryChannelLayer

from adey_apps.rag.constants import PERSON_AWAY, PERSON_CONTACT_SAVED, PERSON_REPLY_PREFIX, STANDARD_GREETING
from adey_apps.rag.consumers import ChatConsumer
from adey_apps.rag.handoff import conversation_group
from adey_apps.rag.models import HumanHandOff, Message
from adey_apps.rag.passes import PassResult
from adey_apps.rag.router import Route
from adey_apps.rag.tests.live import customer_socket
from adey_apps.rag.person_request import open_request


@pytest.fixture
def consumer(settings, chat, mocker, subscribe_owner):
    settings.FRONTEND_URLS = ["http://localhost:3000"]
    consumer = ChatConsumer()
    consumer.scope = {
        "headers": [
            (b"cookie", b"user_session_id=session-1"),
            (b"origin", b"http://localhost:3000"),
        ],
        "url_route": {"kwargs": {"chat_id": str(chat.identifier)}},
    }
    consumer.channel_layer = InMemoryChannelLayer()
    consumer.channel_name = "test-channel"
    mocker.patch.object(consumer, "accept")
    mocker.patch.object(consumer, "send_json")
    subscribe_owner(chat)
    return consumer


@pytest.mark.django_db
def test_consumer_connect_does_not_answer(consumer, mocker):
    answer = mocker.patch("adey_apps.rag.consumers.answer")

    consumer.connect()

    consumer.accept.assert_called_once()
    answer.assert_not_called()


@pytest.mark.django_db
def test_consumer_answers_message_and_sends_sources(consumer, chat, mocker):
    sources = [{"title": "T", "page": 2}]
    answer = mocker.patch("adey_apps.rag.consumers.answer", return_value=PassResult("answer", sources))
    consumer.connect()

    consumer.receive_json({"type": "message", "message": "hi"})

    question = Message.objects.get(message="hi")
    answer.assert_called_once_with(chat, "session-1", "hi", before_id=question.id)
    consumer.send_json.assert_called_with(
        {"type": "message", "message_type": "AI", "message": "answer", "sources": sources}
    )
    assert Message.objects.filter(chat=chat, session_id="session-1", message="answer").count() == 1


@pytest.mark.django_db(transaction=True)
def test_limit_passes_question_and_follow_up_to_team(chat, mocker, settings, subscribe_owner, alert):
    settings.FRONTEND_URLS = ["http://localhost:3000"]
    mocker.patch("adey_apps.rag.limits.send_usage_warning.delay")
    subscribe_owner(chat, 0)
    answer = mocker.patch("adey_apps.rag.consumers.answer")
    HumanHandOff.objects.create(bot=chat, session_id="a", is_handoff=False)

    async def scenario():
        async with customer_socket(chat, "a") as customer:
            await customer.receive_json_from()  # greeting
            await customer.send_json_to({"type": "message", "message": "hi"})
            frame = await customer.receive_json_from()
            assert frame == {
                "type": "message", "message_type": "AI", "sender": "SYSTEM",
                "message": PERSON_AWAY["en"],
            }
            await customer.send_json_to({"type": "message", "message": "more"})
            assert await customer.receive_nothing()
            await customer.send_json_to({"type": "message", "message": "sam@example.com"})
            assert (await customer.receive_json_from())["message"] == PERSON_CONTACT_SAVED["en"]

    async_to_sync(scenario)()
    answer.assert_not_called()
    assert not HumanHandOff.objects.get(bot=chat, session_id="a").is_handoff
    assert alert.delay.call_count == 2
    assert open_request(chat, "a").contact == "sam@example.com"
    messages = Message.objects.filter(chat=chat, session_id="a").order_by("id")
    assert list(messages.filter(message_type="HUMAN").values_list("message", flat=True)) == ["hi", "more", "sam@example.com"]
    assert messages.filter(message_type="SYSTEM").count() == 2


@pytest.mark.django_db
def test_takeover_silences_ai_on_open_socket(consumer, chat, mocker):
    answer = mocker.patch("adey_apps.rag.consumers.answer")
    consumer.connect()
    HumanHandOff.objects.create(bot=chat, session_id="session-1", is_handoff=True)

    consumer.receive_json({"type": "message", "message": "hi"})

    answer.assert_not_called()
    assert Message.objects.filter(message="hi", message_type="HUMAN").exists()


@pytest.mark.django_db
def test_takeover_of_another_assistant_does_not_silence_this_one(consumer, chat_factory, mocker):
    answer = mocker.patch("adey_apps.rag.consumers.answer", return_value=PassResult("answer"))
    HumanHandOff.objects.create(bot=chat_factory(), session_id="session-1", is_handoff=True)
    consumer.connect()

    consumer.receive_json({"type": "message", "message": "hi"})

    answer.assert_called_once()


@pytest.mark.django_db
def test_takeover_while_ai_is_answering_drops_the_answer(consumer, chat, mocker):
    def take_over(*args, **kwargs):
        assert Message.objects.filter(message="hi").exists()  # the agent can already see the question
        HumanHandOff.objects.create(bot=chat, session_id="session-1", is_handoff=True)
        return PassResult("too late")

    mocker.patch("adey_apps.rag.consumers.answer", side_effect=take_over)
    consumer.connect()
    consumer.send_json.reset_mock()

    consumer.receive_json({"type": "message", "message": "hi"})

    consumer.send_json.assert_not_called()
    assert not Message.objects.filter(message="too late").exists()


@pytest.mark.django_db
def test_question_is_kept_when_the_ai_fails(consumer, mocker):
    mocker.patch("adey_apps.rag.consumers.answer", side_effect=RuntimeError)
    consumer.connect()

    consumer.receive_json({"type": "message", "message": "hi"})

    consumer.send_json.assert_called_with({"type": "error", "message": "Server error!"})
    assert Message.objects.filter(message="hi").exists()


@pytest.mark.django_db
@pytest.mark.parametrize("session_id", ["a b/ü%", "x" * 256])
def test_conversation_group_is_always_a_valid_name(chat, session_id):
    assert InMemoryChannelLayer().valid_group_name(conversation_group(chat, session_id))


def from_customer_site(consumer, chat, origin, query=b""):
    chat.allowed_urls = ["https://shop.example/help"]
    chat.save()
    consumer.scope["headers"] = [(b"origin", origin)]
    consumer.scope["query_string"] = query


@pytest.mark.django_db
def test_widget_connects_with_its_own_session_id_and_no_cookie(consumer, chat):
    session_id = "0123456789abcdef0123456789abcdef"
    from_customer_site(consumer, chat, b"https://shop.example", b"session_id=" + session_id.encode())

    consumer.connect()

    consumer.accept.assert_called_once()
    assert Message.objects.get(chat=chat).session_id == session_id


@pytest.mark.django_db
@pytest.mark.parametrize("origin, query", [
    (b"https://shop.example", b""),
    (b"https://shop.example", b"session_id=nope"),
    (b"https://evil.example", b"session_id=0123456789abcdef0123456789abcdef"),
    (b"", b"session_id=0123456789abcdef0123456789abcdef"),
])
def test_widget_is_denied_without_a_session_or_from_another_site(consumer, chat, origin, query):
    from_customer_site(consumer, chat, origin, query)

    with pytest.raises(DenyConnection):
        consumer.connect()


def say(consumer, *texts):
    for text in texts:
        consumer.receive_json({"type": "message", "message": text})


@pytest.fixture
def alert(mocker):
    return mocker.patch("adey_apps.rag.person_request.send_person_alert")


REFUSAL = PassResult("sorry", refused=True)


@pytest.mark.django_db
@pytest.mark.parametrize("failure", [{"return_value": REFUSAL}, {"side_effect": RuntimeError}])
def test_second_failure_in_a_row_asks_for_a_person(consumer, chat, alert, mocker, failure):
    mocker.patch("adey_apps.rag.consumers.answer", **failure)
    consumer.connect()
    say(consumer, "one")
    assert open_request(chat, "session-1") is None
    say(consumer, "two")
    assert open_request(chat, "session-1").reason == "repeated_failure"
    frame = consumer.send_json.call_args.args[0]
    assert (frame["type"], frame["message_type"]) == ("message", "AI")
    assert frame["message"].startswith("I'm sorry I couldn't help with that. ")
    assert Message.objects.filter(message=frame["message"], message_type="AI").count() == 1
    assert Message.objects.get(message="two").unanswered


@pytest.mark.django_db
def test_failures_that_are_not_in_a_row_do_not_ask_for_a_person(consumer, chat, alert, mocker):
    mocker.patch("adey_apps.rag.consumers.answer", side_effect=[REFUSAL, PassResult("answer"), REFUSAL])
    consumer.connect()
    say(consumer, "one", "two", "three")
    assert open_request(chat, "session-1") is None


@pytest.mark.django_db
def test_failures_after_the_team_was_alerted_get_the_ordinary_refusal(consumer, alert, mocker):
    mocker.patch("adey_apps.rag.consumers.answer", return_value=REFUSAL)
    consumer.connect()
    say(consumer, "one", "two", "three")
    assert consumer.send_json.call_args.args[0]["message"] == "sorry"
    assert alert.delay.call_count == 1


@pytest.mark.django_db
def test_takeover_while_the_ai_is_failing_stays_quiet(consumer, chat, alert, mocker):
    mocker.patch("adey_apps.rag.consumers.answer", side_effect=RuntimeError)
    consumer.connect()
    say(consumer, "one")

    def take_over(*args, **kwargs):
        HumanHandOff.objects.create(bot=chat, session_id="session-1", is_handoff=True)
        raise RuntimeError

    mocker.patch("adey_apps.rag.consumers.answer", side_effect=take_over)
    consumer.send_json.reset_mock()
    say(consumer, "two")
    consumer.send_json.assert_not_called()
    alert.delay.assert_not_called()


TURN = {"type": "message", "client_id": "turn-1", "message": "hours?"}


@pytest.mark.django_db
def test_retry_replays_checked_reply_even_after_quota(consumer, chat, mocker):
    sources = [{"title": "Hours", "page": 1}]
    answer = mocker.patch("adey_apps.rag.consumers.answer", return_value=PassResult("nine", sources))
    consumer.connect()
    consumer.receive_json(TURN)
    reply = consumer.send_json.call_args.args[0]
    plan = chat.user.subscription.plan
    plan.max_request_per_month = 0
    plan.save()
    mocker.patch.object(consumer, "close")
    consumer.receive_json(TURN)
    assert consumer.send_json.call_args.args[0] == reply
    assert reply["client_id"] == TURN["client_id"]
    assert reply["sources"] == sources
    answer.assert_called_once()
    assert Message.objects.filter(message="hours?").count() == 1


@pytest.mark.django_db
def test_failed_turn_can_retry_without_duplicate_question(consumer, mocker):
    mocker.patch("adey_apps.rag.consumers.answer", side_effect=[RuntimeError, PassResult("nine")])
    consumer.connect()
    consumer.receive_json(TURN)
    consumer.receive_json(TURN)
    assert not Message.objects.get(message="hours?").unanswered
    assert consumer.send_json.call_args.args[0]["message"] == "nine"


@pytest.mark.django_db
def test_handoff_ack_survives_handback(consumer, chat, mocker):
    answer = mocker.patch("adey_apps.rag.consumers.answer")
    consumer.connect()
    handoff = HumanHandOff.objects.create(bot=chat, session_id="session-1", is_handoff=True)
    consumer.receive_json(TURN)
    handoff.delete()
    consumer.receive_json(TURN)
    answer.assert_not_called()
    assert consumer.send_json.call_args.args[0]["type"] == "done"


@pytest.mark.django_db(transaction=True)
def test_slow_reply_during_reconnect_and_missed_team_message(chat, settings, mocker, subscribe_owner):
    import asyncio
    from threading import Event

    from asgiref.sync import async_to_sync

    from adey_apps.rag.handoff import post_to_customer
    from adey_apps.rag.tests.live import call, customer_socket

    settings.FRONTEND_URLS = ["http://localhost:3000"]
    subscribe_owner(chat)
    release = Event()

    def slow(*args, **kwargs):
        release.wait(3)
        return PassResult("checked")

    answer = mocker.patch("adey_apps.rag.consumers.answer", side_effect=slow)

    async def scenario():
        async with customer_socket(chat, "session-1") as first:
            await first.receive_json_from()
            await first.send_json_to(TURN)
            ack = await first.receive_json_from()
            assert ack["type"] == "ack"
            await first.send_input({"type": "websocket.disconnect", "code": 1006})
            async with customer_socket(chat, "session-1") as second:
                await second.send_json_to(TURN)
                assert (await second.receive_json_from())["type"] == "pending"
                release.set()
        await call(post_to_customer, chat, "session-1", "Sam here", "AGENT")
        async with customer_socket(chat, "session-1") as third:
            await asyncio.sleep(0.15)
            await third.send_json_to({"type": "sync", "after": ack["id"]})
            rows = (await third.receive_json_from())["messages"]
            assert [(r["sender"], r["message"]) for r in rows] == [("AI", "checked"), ("AGENT", "Sam here")]

    async_to_sync(scenario)()
    answer.assert_called_once()


@pytest.mark.django_db
def test_same_id_is_scoped_to_visitor_and_rejects_changed_text(consumer, mocker):
    answer = mocker.patch("adey_apps.rag.consumers.answer", side_effect=[PassResult("one"), PassResult("two")])
    consumer.connect()
    consumer.receive_json(TURN)
    consumer.receive_json({**TURN, "message": "different"})
    assert consumer.send_json.call_args.args[0]["type"] == "error"
    consumer.session_id = "session-2"
    consumer.receive_json(TURN)
    assert consumer.send_json.call_args.args[0]["message"] == "two"
    assert answer.call_count == 2


@pytest.mark.django_db
def test_late_answer_cannot_replace_recovered_turn(consumer, mocker):
    from datetime import timedelta

    from adey_apps.rag.delivery import finish

    consumer.connect()
    mocker.patch("adey_apps.rag.consumers.answer", return_value=PassResult("recovered"))
    question = Message.objects.create(
        chat=consumer.chat, session_id=consumer.session_id, message_type="HUMAN",
        client_id=TURN["client_id"], message=TURN["message"], delivery="processing",
    )
    question.updated -= timedelta(minutes=4)
    Message.objects.filter(pk=question.pk).update(updated=question.updated)
    consumer.receive_json(TURN)
    finish(question, PassResult("late"))
    assert list(Message.objects.filter(client_id=TURN["client_id"], message_type="AI").values_list(
        "message", flat=True
    )) == ["recovered"]


@pytest.mark.django_db
def test_second_failed_attempt_offers_a_person_once(consumer, chat, alert, mocker):
    answer = mocker.patch("adey_apps.rag.consumers.answer", side_effect=RuntimeError)
    consumer.connect()
    consumer.receive_json(TURN)
    alert.delay.assert_not_called()
    consumer.receive_json(TURN)
    offer = consumer.send_json.call_args.args[0]
    assert offer["type"] == "message"
    assert open_request(chat, "session-1").reason == "repeated_failure"
    consumer.receive_json(TURN)
    assert consumer.send_json.call_args.args[0] == offer
    assert answer.call_count == 2
    alert.delay.assert_called_once()


@pytest.mark.django_db
def test_failed_retry_over_limit_goes_to_team_once(consumer, chat, mocker, alert):
    warning = mocker.patch("adey_apps.rag.limits.send_usage_warning.delay")
    answer = mocker.patch("adey_apps.rag.consumers.answer", side_effect=RuntimeError)
    consumer.connect()
    consumer.receive_json(TURN)
    plan = chat.user.subscription.plan
    plan.max_request_per_month = 0
    plan.save()
    consumer.receive_json(TURN)
    answer.assert_called_once()
    frame = consumer.send_json.call_args.args[0]
    assert frame["client_id"] == TURN["client_id"]
    assert frame["type"] == "done"
    consumer.receive_json(TURN)
    assert consumer.send_json.call_args.args[0] == frame
    assert Message.objects.filter(message_type="HUMAN").count() == 1
    assert Message.objects.get(message_type="SYSTEM").message == PERSON_AWAY["en"]
    assert open_request(chat, "session-1").reason == "limit_reached"
    alert.delay.assert_called_once()
    warning.assert_called_once()


@pytest.mark.django_db
@pytest.mark.parametrize("text", ["bad\x00text", "\ud83d", None])
def test_unstorable_text_does_not_block_next_turn(consumer, mocker, text):
    answer = mocker.patch("adey_apps.rag.consumers.answer", return_value=PassResult("nine"))
    consumer.connect()
    consumer.receive_json({**TURN, "message": text})
    frame = consumer.send_json.call_args.args[0]
    assert (frame["type"], frame["client_id"]) == ("error", TURN["client_id"])
    consumer.receive_json({**TURN, "client_id": "next"})
    answer.assert_called_once()
    assert consumer.send_json.call_args.args[0]["message"] == "nine"


@pytest.mark.django_db(transaction=True)
def test_limit_resend_and_reconnect_deliver_each_notice_once(chat, settings, subscribe_owner, alert, mocker):
    settings.FRONTEND_URLS = ["http://localhost:3000"]
    subscribe_owner(chat, 0)
    warning = mocker.patch("adey_apps.rag.limits.send_usage_warning.delay")
    answer = mocker.patch("adey_apps.rag.consumers.answer")
    contact = {**TURN, "client_id": "contact", "message": "sam@example.com"}

    async def scenario():
        async with customer_socket(chat, "a") as first:
            await first.receive_json_from()
            await first.send_json_to(TURN)
            done = await first.receive_json_from()
            assert done["type"] == "done" and done["client_id"] == TURN["client_id"]
        async with customer_socket(chat, "a") as second:
            await second.send_json_to({"type": "sync", "after": done["id"]})
            rows = (await second.receive_json_from())["messages"]
            assert [(r["sender"], r["message"]) for r in rows] == [("SYSTEM", PERSON_AWAY["en"])]
            await second.send_json_to(TURN)
            assert await second.receive_json_from() == done
            await second.send_json_to(contact)
            saved = await second.receive_json_from()
            assert saved["type"] == "done" and saved["client_id"] == "contact"
            assert (await second.receive_json_from())["message"] == PERSON_CONTACT_SAVED["en"]
            await second.send_json_to(contact)
            assert await second.receive_json_from() == saved
            assert await second.receive_nothing()

    async_to_sync(scenario)()
    answer.assert_not_called()
    assert Message.objects.filter(message_type="HUMAN").count() == 2
    assert Message.objects.filter(message_type="SYSTEM").count() == 2
    assert open_request(chat, "a").contact == "sam@example.com"
    assert alert.delay.call_count == 2
    warning.assert_called_once_with(chat.user.email, 1, 0)


@pytest.mark.django_db
def test_retry_at_last_allowed_question_does_not_consume_another(consumer, chat, mocker):
    plan = chat.user.subscription.plan
    plan.max_request_per_month = 1
    plan.save()
    warning = mocker.patch("adey_apps.rag.limits.send_usage_warning.delay")
    mocker.patch("adey_apps.rag.consumers.answer", side_effect=[RuntimeError, PassResult("nine")])
    consumer.connect()
    consumer.receive_json(TURN)
    consumer.receive_json(TURN)
    assert consumer.send_json.call_args.args[0]["message"] == "nine"
    warning.assert_called_once_with(chat.user.email, 1, 1)
    assert Message.objects.filter(message_type="HUMAN").count() == 1


@pytest.mark.django_db
def test_language_is_remembered_even_when_answering_fails(consumer, chat, mocker, alert):
    chat.reply_languages = ["pl"]
    chat.save()
    mocker.patch("adey_apps.rag.router.route", return_value=Route("knowledge", "x", "pl"))
    mocker.patch("adey_apps.rag.router.RagPass").return_value.run.side_effect = RuntimeError("openai down")
    consumer.connect()
    say(consumer, "ile trwa dostawa?", "halo?")
    assert Message.objects.get(message="ile trwa dostawa?").language == "pl"
    reply = PERSON_REPLY_PREFIX["repeated_failure"]["pl"] + PERSON_AWAY["pl"]
    assert consumer.send_json.call_args.args[0]["message"] == reply


@pytest.mark.django_db
@pytest.mark.parametrize("query, language", [(b"lang=pl", "pl"), (b"", "en"), (b"lang=xx", "en")])
def test_greets_in_the_widget_language_once(consumer, query, language):
    consumer.scope["query_string"] = query
    consumer.connect()
    greeting = Message.objects.get()
    assert (greeting.message, greeting.language) == (STANDARD_GREETING[language], language)
    assert consumer.send_json.call_args.args[0]["message"] == STANDARD_GREETING[language]

    consumer.connect()
    assert Message.objects.count() == 1


def reconnect(consumer):
    consumer.scope["query_string"] = b"lang=pl"
    consumer.connect()


def switch(consumer):
    consumer.receive_json({"type": "language", "lang": "pl"})


@pytest.mark.django_db
@pytest.mark.parametrize("change", [reconnect, switch])
def test_unanswered_greeting_follows_the_widget_language(consumer, chat, change):
    chat.reply_languages = ["pl"]
    chat.save()
    consumer.connect()
    change(consumer)
    greeting = Message.objects.get()
    assert (greeting.message, greeting.language) == (STANDARD_GREETING["pl"], "pl")
    assert chat.session_language("session-1") == "pl"


@pytest.mark.django_db
@pytest.mark.parametrize("change", [reconnect, switch])
def test_answered_greeting_stays(consumer, mocker, change):
    mocker.patch("adey_apps.rag.consumers.answer", return_value=PassResult("nine"))
    consumer.connect()
    say(consumer, "hours?")
    change(consumer)
    assert Message.objects.order_by("id").first().message == STANDARD_GREETING["en"]


@pytest.mark.django_db
@pytest.mark.parametrize("lang", ["xx", None, ["pl"], {}])
def test_unknown_language_changes_nothing(consumer, lang):
    consumer.connect()
    consumer.receive_json({"type": "language", "lang": lang})
    assert Message.objects.get().language == "en"
