import pytest
from asgiref.sync import async_to_sync
from channels.exceptions import DenyConnection
from channels.layers import InMemoryChannelLayer

from adey_apps.rag.constants import PERSON_AWAY, PERSON_CONTACT_SAVED
from adey_apps.rag.consumers import ChatConsumer
from adey_apps.rag.handoff import conversation_group
from adey_apps.rag.models import HumanHandOff, Message
from adey_apps.rag.passes import PassResult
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
                "message": PERSON_AWAY,
            }
            await customer.send_json_to({"type": "message", "message": "more"})
            assert await customer.receive_nothing()
            await customer.send_json_to({"type": "message", "message": "sam@example.com"})
            assert (await customer.receive_json_from())["message"] == PERSON_CONTACT_SAVED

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
