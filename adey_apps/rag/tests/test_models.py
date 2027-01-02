import pytest

from adey_apps.rag.constants import STANDARD_GREETING
from adey_apps.rag.models import Message

pytestmark = pytest.mark.django_db


def test_default_language_is_always_allowed(chat_factory):
    assert chat_factory(widget_language="pl", reply_languages=["en", "pl"]).languages == ["pl", "en"]
    assert chat_factory().languages == ["en"]


def test_session_language_is_the_last_clear_one(chat_factory):
    chat = chat_factory(reply_languages=["pl", "am"])
    assert chat.session_language("s") == "en"
    Message.objects.create(chat=chat, session_id="s", message="ሰላም", message_type="AI", language="am")
    assert chat.session_language("s") == "am"
    for language in ("pl", ""):
        Message.objects.create(chat=chat, session_id="s", message="x", message_type="HUMAN", language=language)
    Message.objects.create(chat=chat, session_id="other", message="x", message_type="HUMAN", language="am")
    assert chat.session_language("s") == "pl"
    chat.reply_languages = []
    assert chat.session_language("s") == "en"


def test_greeting_per_language(chat_factory):
    chat = chat_factory(intro_text="Welcome to our shop!", greetings={"pl": "Witamy!", "am": " "})
    assert chat.greeting("en") == "Welcome to our shop!"
    assert chat.greeting("pl") == "Witamy!"
    assert chat.greeting("am") == STANDARD_GREETING["am"]


def test_untouched_standard_greeting_is_translated(chat_factory):
    assert chat_factory(widget_language="pl").greeting("pl") == STANDARD_GREETING["pl"]
