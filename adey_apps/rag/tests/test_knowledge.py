import io
import threading
from datetime import timedelta
from uuid import uuid4

import pytest
import sqlalchemy
from celery.exceptions import SoftTimeLimitExceeded
from django.core.files.base import ContentFile
from django.db import connection, transaction
from django.urls import reverse
from django.utils.timezone import now
from langchain_core.documents import Document
from langchain_core.embeddings import DeterministicFakeEmbedding
from pypdf import PdfWriter
from rest_framework_simplejwt.tokens import AccessToken

from adey_apps.rag import db as rag_db
from adey_apps.rag import ingest, knowledge
from adey_apps.rag.constants import (
    DOCUMENT_BUILD_FAILED, DOCUMENT_LOCKED, DOCUMENT_NO_TEXT, DOCUMENT_RETRY, DOCUMENT_UNFINISHED, DOCUMENT_UNREADABLE
)
from adey_apps.rag.knowledge import build_next, claim
from adey_apps.rag.models import Message, Resource
from adey_apps.rag.passes import recent_history
from adey_apps.rag.retrieval import hybrid_search


@pytest.fixture
def embedded(pg_vector_db, mocker):
    """Every text that was paid for, in order."""
    texts = []

    class Embeddings(DeterministicFakeEmbedding):
        def embed_documents(self, batch):
            texts.extend(batch)
            return super().embed_documents(batch)

    mocker.patch.object(rag_db, "get_rag_embeddings", lambda: Embeddings(size=1536))
    mocker.patch("adey_apps.rag.ingest.to_english", side_effect=lambda batch: batch)
    return texts


@pytest.fixture
def add(chat, resource_factory):
    def add(text, name="Hours", bot=chat, **fields):
        content = text if isinstance(text, bytes) else text.encode()
        return resource_factory(chat=bot, name=name, document=ContentFile(content, name="f"), **{"document_type": "TXT"} | fields)
    return add


def replace(resource, text):
    resource = Resource.objects.get(pk=resource.pk)
    resource.document = ContentFile(text if isinstance(text, bytes) else text.encode(), name="f")
    resource.save()


def answers(chat):
    """What customers can get, without the titles."""
    return sorted(c.text.partition("\n\n")[2] for c in hybrid_search(str(chat.identifier), "open price"))


def state(resource):
    resource.refresh_from_db()
    return resource.build_status, resource.build_error


def stored():
    with rag_db.get_vector_engine().connect() as conn:
        return conn.execute(sqlalchemy.text("SELECT count(*) FROM rag_chunks")).scalar()


def forget_last_try():
    Resource.objects.update(build_seen=now() - timedelta(minutes=5))


def during_staging(mocker, action, times=1):
    """Run action in the middle of a build, after the passages were embedded and before they are saved."""
    real, left = ingest.stage_chunks, [action] * times

    def stage(chunks):
        if left:
            left.pop()()
        real(chunks)

    mocker.patch("adey_apps.rag.ingest.stage_chunks", side_effect=stage)


def test_old_version_answers_until_the_new_one_is_ready(embedded, chat, add, mocker):
    resource = add("Open 9-5")
    assert build_next() and state(resource) == ("live", "")
    replace(resource, "Open 8-4")
    seen = []
    during_staging(mocker, lambda: seen.append((answers(chat), Resource.objects.get().previous_live)))
    swap = ingest.swap_chunks
    mocker.patch("adey_apps.rag.ingest.swap_chunks", side_effect=lambda *a: (seen.append((answers(chat), True)), swap(*a)))
    assert build_next()
    assert seen == [(["Open 9-5"], True)] * 2
    assert answers(chat) == ["Open 8-4"]
    assert stored() == 1
    assert build_next() is False


def test_replaced_text_does_not_return_through_the_conversation(embedded, chat, add):
    resource = add("Open 9-5")
    build_next()
    replace(resource, "Open 8-4")
    Message.objects.create(chat=chat, session_id="s", message="We open at 9.", message_type="AI")
    build_next()
    assert recent_history(chat, "s") == []


def test_only_changed_text_is_embedded_again(embedded, chat, add):
    rows = [f"kb{i},{i}0" + "x" * 900 for i in range(5)]
    resource = add("code,price\n" + "\n".join(rows), document_type="CSV")
    build_next()
    assert len(embedded) == 5
    replace(resource, "code,price\n" + "\n".join(["new,1" + "y" * 900, *rows[:4]]))
    build_next()
    assert len(embedded) == 6
    assert len(answers(chat)) == 5


def test_killed_build_resumes_without_paying_again(embedded, chat, add, mocker):
    mocker.patch("adey_apps.rag.ingest.BUILD_BATCH", 1)
    resource = add("code,price\n" + "\n".join(f"kb{i},1" + "x" * 900 for i in range(4)), document_type="CSV")
    real, calls = ingest.stage_chunks, []

    def killed(chunks):
        calls.append(1)
        if len(calls) == 3:
            raise SystemExit
        real(chunks)

    mocker.patch("adey_apps.rag.ingest.stage_chunks", side_effect=killed)
    with pytest.raises(SystemExit):
        build_next()
    assert state(resource)[0] == "building" and resource.build_progress == 50
    assert answers(chat) == []
    assert build_next() is False  # it may still be alive
    forget_last_try()
    assert build_next()
    assert state(resource)[0] == "live"
    assert len(embedded) == len(set(embedded)) == 4


@pytest.mark.parametrize("change, left", [
    (lambda r: replace(r, "Open 7-3"), ["Open 7-3"]),
    (lambda r: Resource.objects.get(pk=r.pk).delete(), []),
    (lambda r: Resource.objects.filter(pk=r.pk).update(is_internal=True), []),
])
def test_change_during_a_build_wins(embedded, chat, add, mocker, change, left):
    resource = add("Open 9-5")
    during_staging(mocker, lambda: change(resource))
    assert build_next()
    assert answers(chat) == []
    while build_next():
        pass
    assert answers(chat) == left
    assert stored() == len(left)


def test_outdated_build_cannot_hide_text_that_went_live(embedded, chat, add, mocker):
    """Two quick replacements that share text, built by two workers at once."""
    resource = add("Open 9-5")

    def newer_build():
        replace(resource, "Open 9-5")
        assert build_next()
        assert answers(chat) == ["Open 9-5"]

    during_staging(mocker, newer_build)
    build_next()
    assert answers(chat) == ["Open 9-5"]
    assert state(resource) == ("live", "")


@pytest.mark.parametrize("ending", [None, RuntimeError("late failure")])
def test_build_that_was_taken_over_changes_nothing(embedded, chat, add, mocker, ending):
    resource = add("Open 9-5")

    def taken_over():
        forget_last_try()
        assert claim().build_attempts == 2
        Resource.objects.update(build_progress=40)
        if ending:
            raise ending

    during_staging(mocker, taken_over)
    assert build_next()
    resource.refresh_from_db()
    assert (resource.build_status, resource.build_attempts, resource.build_progress) == ("building", 2, 40)


def test_crash_right_after_the_swap_heals(embedded, chat, add, mocker):
    resource = add("Open 9-5")
    build_next()
    replace(resource, "Open 8-4")
    real = ingest.swap_chunks

    def crash(*args):
        real(*args)
        raise SystemExit

    patched = mocker.patch("adey_apps.rag.ingest.swap_chunks", side_effect=crash)
    with pytest.raises(SystemExit):
        build_next()
    # the new text already answers, only the row still says "building"
    assert answers(chat) == ["Open 8-4"]
    assert state(resource)[0] == "building" and resource.previous_live
    patched.side_effect = real
    forget_last_try()
    paid = len(embedded)
    assert build_next()
    assert state(resource) == ("live", "") and not resource.previous_live
    assert answers(chat) == ["Open 8-4"] and len(embedded) == paid


def test_documents_with_the_same_text_do_not_share_passages(embedded, chat, chat_factory, add, client):
    other_bot = chat_factory()
    first, second = add("Open 9-5"), add("Open 9-5")
    namesake = add("Open 9-5", bot=other_bot, slug=first.slug)
    while build_next():
        pass
    assert stored() == 3
    replace(first, "Open 8-4")
    build_next()
    assert answers(chat) == ["Open 8-4", "Open 9-5"]
    client.force_login(chat.user)
    assert client.delete(reverse("resource-detail", args=[chat.slug, second.slug])).status_code in (204, 401)
    second.delete()
    rag_db.delete_document_chunks(str(chat.identifier), second.slug)
    assert answers(chat) == ["Open 8-4"]
    assert answers(other_bot) == ["Open 9-5"] and state(namesake)[0] == "live"


def test_bad_document_does_not_stop_the_others(embedded, chat, add):
    first, bad, last = add("Open 9-5"), add(b"%PDF-1.4\nbroken", document_type="PDF"), add("Price 5")
    while build_next():
        pass
    assert [state(r) for r in (first, bad, last)] == [("live", ""), ("failed", DOCUMENT_UNREADABLE), ("live", "")]
    assert answers(chat) == ["Open 9-5", "Price 5"]


def make_pdf(password=None):
    writer, out = PdfWriter(), io.BytesIO()
    writer.add_blank_page(100, 100)
    if password:
        writer.encrypt(password)
    writer.write(out)
    return out.getvalue()


@pytest.mark.parametrize("content, kind, error", [
    (make_pdf(), "PDF", DOCUMENT_NO_TEXT),
    (make_pdf("secret"), "PDF", DOCUMENT_LOCKED),
    (b" \n ", "TXT", DOCUMENT_NO_TEXT),
    (b"{", "JSON", DOCUMENT_UNREADABLE),
])
def test_unusable_replacement_explains_itself_and_keeps_the_old_answers(embedded, chat, add, content, kind, error):
    resource = add("Open 9-5")
    build_next()
    Resource.objects.update(document_type=kind)
    replace(resource, content)
    build_next()
    assert state(resource) == ("failed", error)
    assert resource.previous_live and answers(chat) == ["Open 9-5"]


def test_replacement_that_looks_internal_waits_while_the_old_version_answers(embedded, chat, add):
    resource = add("Open 9-5")
    build_next()
    replace(resource, "Staff only: door code 1234")
    build_next()
    assert state(resource) == ("review", "")
    assert resource.previous_live and answers(chat) == ["Open 9-5"]
    assert not any("1234" in text for text in embedded)
    assert build_next() is False


@pytest.mark.parametrize("failure, message", [
    (RuntimeError("openai down"), DOCUMENT_BUILD_FAILED), (SoftTimeLimitExceeded(), DOCUMENT_UNFINISHED),
])
def test_gives_up_after_three_tries(embedded, add, mocker, failure, message):
    resource = add("Open 9-5")
    mocker.patch("adey_apps.rag.ingest.stage_chunks", side_effect=failure)
    for expected in [("waiting", DOCUMENT_RETRY)] * 2 + [("failed", message)]:
        assert build_next()
        assert state(resource) == expected
        assert build_next() is False  # not again right away
        forget_last_try()
    assert build_next() is False


def test_time_limit_while_reading_is_not_an_unreadable_file(embedded, add, mocker):
    resource = add("Open 9-5")
    mocker.patch("adey_apps.rag.ingest._read_document", side_effect=SoftTimeLimitExceeded())
    build_next()
    assert state(resource) == ("waiting", DOCUMENT_RETRY)


def test_document_that_kills_every_worker_fails(embedded, add):
    resource = add("Open 9-5")
    for _ in range(3):
        assert claim() == resource
        forget_last_try()
    assert claim() is None
    assert state(resource) == ("failed", DOCUMENT_UNFINISHED)


def test_heartbeat_keeps_a_slow_build_from_being_taken_over(embedded, add, mocker):
    resource = add("Open 9-5")
    mocker.patch.object(knowledge, "HEARTBEAT", 0.05)
    beaten = threading.Event()

    def slow():
        forget_last_try()
        for _ in range(100):
            if Resource.objects.get().build_seen > now() - timedelta(minutes=1):
                return beaten.set()
            beaten.wait(0.05)

    during_staging(mocker, slow)
    build_next()
    assert beaten.is_set() and state(resource)[0] == "live"


def test_text_postgres_cannot_store_is_dropped(embedded, chat, add):
    resource = add(b"Open\x00 9-5")
    build_next()
    assert state(resource) == ("live", "")
    assert answers(chat) == ["Open 9-5"]


def test_confidential_text_before_an_unclosed_marker_waits_for_review(embedded, chat, add):
    resource = add("STRICTLY CONFIDENTIAL. Anna earns 5000.\n[internal] more", name="Payroll 2026")
    build_next()
    assert state(resource) == ("review", "")
    assert answers(chat) == [] and embedded == []


def test_tries_are_spread_over_half_an_hour(embedded, add, mocker):
    resource = add("Open 9-5")
    mocker.patch("adey_apps.rag.ingest.stage_chunks", side_effect=RuntimeError("openai down"))
    for minutes in (2, 32):
        assert build_next()
        assert state(resource) == ("waiting", DOCUMENT_RETRY)
        due = resource.build_seen + knowledge.RETRY_AFTER
        assert timedelta(minutes=minutes - 1) < due - now() <= timedelta(minutes=minutes)
        forget_last_try()
    assert build_next()
    assert state(resource) == ("failed", DOCUMENT_BUILD_FAILED)


@pytest.mark.parametrize("internal, left", [(False, ["Open 8-4"]), (True, [])])
def test_change_after_a_crash_right_after_the_swap(embedded, chat, add, mocker, internal, left):
    resource = add("Open 9-5")
    build_next()
    replace(resource, "Open 8-4")
    real = ingest.swap_chunks

    def crash(*args):
        real(*args)
        raise SystemExit

    mocker.patch("adey_apps.rag.ingest.swap_chunks", side_effect=crash)
    with pytest.raises(SystemExit):
        build_next()
    replace(resource, " ")
    if internal:
        resource.refresh_from_db()
        resource.is_internal = True
        resource.save()
    assert answers(chat) == left
    resource.refresh_from_db()
    assert resource.previous_live is not internal
    assert not internal or resource.live_version is None


@pytest.mark.parametrize("change", ["replace", "rename"])
def test_accepting_one_version_does_not_accept_the_next(embedded, chat, add, client, change):
    resource = add("Staff only: gate 1", name="Plan")
    build_next()
    client.force_login(chat.user)
    headers = {"HTTP_AUTHORIZATION": f"Bearer {AccessToken.for_user(chat.user)}"}
    url = reverse("resource-detail", args=[chat.slug, resource.slug])
    client.post(url + "build/", **headers)
    build_next()
    assert state(resource)[0] == "live"
    if change == "replace":
        replace(resource, "Staff only: gate 2")
    else:
        assert client.patch(url, {"name": "Payroll"}, content_type="application/json", **headers).status_code == 200
    build_next()
    assert state(resource)[0] == "review"
    assert answers(chat) == ["Staff only: gate 1"]


@pytest.mark.parametrize("change", [
    lambda r: replace(r, "Open 7-3"), lambda r: Resource.objects.filter(pk=r.pk).update(is_internal=True),
])
def test_change_just_before_going_live_wins(embedded, chat, add, mocker, change):
    """After the last progress update, so only the check under the lock can notice."""
    resource = add("Open 9-5")
    real = ingest._go_live
    mocker.patch("adey_apps.rag.ingest._go_live", side_effect=lambda *a: (change(resource), real(*a)))
    swap = mocker.patch("adey_apps.rag.ingest.swap_chunks")
    assert build_next()
    swap.assert_not_called()
    resource.refresh_from_db()
    assert resource.live_version is None and resource.build_status != "live"
    assert answers(chat) == []


def test_new_slug_during_a_build_keeps_the_live_passages(embedded, chat, add, mocker):
    resource = add("Open 9-5")
    build_next()
    replace(resource, "Open 8-4")
    during_staging(mocker, lambda: Resource.objects.update(slug="moved", version=uuid4()))
    build_next()
    assert answers(chat) == ["Open 9-5"]


def test_two_workers_never_claim_the_same_document(pg_vector_db, add):
    first, second = add("a"), add("b")
    claimed = []

    def other_worker():
        try:
            claimed.append(claim())
        finally:
            connection.close()

    with transaction.atomic():
        Resource.objects.select_for_update().get(pk=first.pk)
        thread = threading.Thread(target=other_worker)
        thread.start()
        thread.join(timeout=5)
        assert claimed == [second]


def test_broken_csv_is_an_unreadable_file(embedded, add):
    resource = add('code,note\nkb1,"never closed\n' + "kb2,x\n" * 30000, document_type="CSV")
    build_next()
    assert state(resource) == ("failed", DOCUMENT_UNREADABLE)


def test_reindex_keeps_a_document_that_went_live_meanwhile(embedded, chat, add, mocker):
    add("Open 9-5")
    during_staging(mocker, lambda: (add("Price 5"), ingest.index_document(Resource.objects.latest("pk"))))
    ingest.index_chat(chat)
    assert answers(chat) == ["Open 9-5", "Price 5"]


def test_passages_of_the_same_version_under_an_old_address_are_replaced(embedded, chat, add):
    """The previous backend stores an Amharic name's passages under an empty slug."""
    resource = add("Open 9-5")
    rag_db.get_chunk_store().add_documents([Document(page_content="Old\n\nOpen 9-5", metadata={
        "chat_id": str(chat.identifier), "resource": "", "version": str(resource.version)})], ids=["old::0"])
    build_next()
    assert answers(chat) == ["Open 9-5"] and stored() == 1
