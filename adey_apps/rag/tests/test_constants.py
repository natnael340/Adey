import re

import pytest

from adey_apps.rag.constants import (
    ASSISTANT_BACK,
    CONVERSATION_FALLBACK,
    LANGUAGE_NAMES,
    PERSON_AVAILABLE,
    PERSON_AWAY,
    PERSON_CONTACT_SAVED,
    PERSON_JOINED,
    PERSON_REPLY_PREFIX,
    RAG_REFUSAL,
    STANDARD_GREETING,
    TOOL_UNAVAILABLE,
)

FIXED = [RAG_REFUSAL, CONVERSATION_FALLBACK, TOOL_UNAVAILABLE, PERSON_AVAILABLE, PERSON_AWAY,
         PERSON_CONTACT_SAVED, PERSON_JOINED, ASSISTANT_BACK, STANDARD_GREETING, *PERSON_REPLY_PREFIX.values()]


@pytest.mark.parametrize("messages", FIXED)
def test_fixed_messages_exist_in_every_language(messages):
    assert set(messages) == set(LANGUAGE_NAMES)
    fields = {code: set(re.findall(r"{\w+}", text)) for code, text in messages.items()}
    assert all(f == fields["en"] for f in fields.values())
    assert len(set(messages.values())) == len(messages)
