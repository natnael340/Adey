import socket
import time

import pytest

from adey_apps.rag import translation


@pytest.fixture
def silent_openai(monkeypatch):
    """A server that accepts the connection and never answers."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        monkeypatch.setenv("OPENAI_API_BASE", f"http://127.0.0.1:{server.getsockname()[1]}/v1")
        yield


def test_a_hanging_translation_falls_back_to_the_question(silent_openai, monkeypatch):
    monkeypatch.setattr(translation, "QUESTION_TIMEOUT", 0.3)
    start = time.monotonic()
    assert translation.question_in_english("የኩባያ ዋጋ") == "የኩባያ ዋጋ"
    assert time.monotonic() - start < 3


def test_a_hanging_translation_stops_a_build(silent_openai, monkeypatch):
    monkeypatch.setattr(translation, "BUILD_TIMEOUT", 0.1)
    with pytest.raises(Exception, match="timed out"):
        translation.to_english(["ዋጋ"])
