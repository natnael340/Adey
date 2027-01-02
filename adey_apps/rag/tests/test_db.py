import threading

import pytest
import sqlalchemy
from langchain_core.documents import Document

from adey_apps.rag import db as rag_db

PG_URL = "postgres://adey:secret@db.example.com:5432/adey?sslmode=require"


# --- unit tests (no database needed) -----------------------------------------


@pytest.mark.parametrize("url, expected", [
    ("postgres://u:p@h:5432/d?sslmode=require", "postgresql://u:p@h:5432/d?sslmode=require"),
    ("postgresql://u:p@h:5432/d", "postgresql://u:p@h:5432/d"),
    ("postgresql+psycopg2://u:p@h/d", "postgresql+psycopg2://u:p@h/d"),
])
def test_sqlalchemy_url_normalizes_postgres_scheme(url, expected):
    assert rag_db._sqlalchemy_url(url) == expected


def test_get_vector_engine_is_created_once_with_pool_settings(settings, mocker):
    settings.PG_VECTOR_DB_URL = PG_URL
    settings.PG_VECTOR_POOL_SIZE = 4
    settings.PG_VECTOR_POOL_MAX_OVERFLOW = 1
    create_engine = mocker.patch.object(rag_db.sqlalchemy, "create_engine")

    assert rag_db.get_vector_engine() is rag_db.get_vector_engine()

    create_engine.assert_called_once_with(
        "postgresql://adey:secret@db.example.com:5432/adey?sslmode=require",
        pool_size=4,
        max_overflow=1,
        pool_pre_ping=True,
        pool_recycle=300,
    )


# --- integration tests (need a Postgres with the pgvector extension) ---------


@pytest.mark.parametrize("url, expected", [
    ("postgres://u:p@h:5432/d?sslmode=require", "postgresql+psycopg://u:p@h:5432/d?sslmode=require"),
    ("postgresql://u:p@h/d", "postgresql+psycopg://u:p@h/d"),
])
def test_async_url_uses_psycopg_driver(url, expected):
    assert rag_db._async_url(url) == expected


def test_create_chunk_table_is_idempotent(pg_vector_db):
    rag_db.create_chunk_table(rag_db.get_pg_engine())
    rag_db.create_chunk_table(rag_db.get_pg_engine())
    with rag_db.get_vector_engine().connect() as connection:
        columns = set(connection.execute(sqlalchemy.text(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'rag_chunks'"
        )).scalars())
        indexes = set(connection.execute(sqlalchemy.text(
            "SELECT indexname FROM pg_indexes WHERE tablename = 'rag_chunks'"
        )).scalars())
    assert {"langchain_id", "content", "embedding", "chat_id", "content_tsv", "langchain_metadata", "search_words"} <= columns
    assert {"rag_chunks_content_tsv_idx", "rag_chunks_chat_id_idx"} <= indexes


def test_chunk_store_round_trip_and_delete_by_chat(pg_vector_db, fake_rag_embeddings):
    store = rag_db.get_chunk_store()
    store.add_documents(
        [Document(page_content="alpha", metadata={"chat_id": "a", "title": "A"}),
         Document(page_content="beta", metadata={"chat_id": "b", "title": "B"})],
        ids=["a:1", "b:1"],
    )
    [doc] = store.similarity_search("alpha", k=5, filter={"chat_id": "a"})
    assert (doc.id, doc.page_content, doc.metadata["title"]) == ("a:1", "alpha", "A")
    rag_db.delete_other_documents("a", [])
    assert store.similarity_search("alpha", k=5, filter={"chat_id": "a"}) == []
    assert len(store.similarity_search("beta", k=5, filter={"chat_id": "b"})) == 1


def test_get_pg_engine_disables_prepared_statements(settings, mocker):
    settings.PG_VECTOR_DB_URL = "postgresql://u:p@h/d"
    rag_db.get_pg_engine.cache_clear()
    mock = mocker.patch.object(rag_db.PGEngine, "from_connection_string")
    try:
        rag_db.get_pg_engine()
    finally:
        rag_db.get_pg_engine.cache_clear()
    assert mock.call_args.kwargs["connect_args"] == {"prepare_threshold": None}


def execute(sql):
    with rag_db.get_vector_engine().begin() as connection:
        return connection.execute(sqlalchemy.text(sql))


def test_schema_change_gives_up_when_the_table_stays_locked(pg_vector_db, monkeypatch):
    monkeypatch.setattr(rag_db, "LOCK_TIMEOUT", "200ms", raising=False)
    # without the fix this waits for the lock, so the blocker lets go after a while
    with rag_db.get_vector_engine().connect() as blocker:
        blocker.execute(sqlalchemy.text("LOCK TABLE rag_chunks IN ROW EXCLUSIVE MODE"))
        release = threading.Timer(3, blocker.rollback)
        release.start()
        try:
            with pytest.raises(sqlalchemy.exc.OperationalError, match="lock timeout"):
                rag_db.create_chunk_table(rag_db.get_pg_engine())
            assert release.is_alive()
        finally:
            release.cancel()


def test_a_passage_locked_by_an_upload_that_fails_is_still_filled(pg_vector_db, fake_rag_embeddings):
    rag_db.get_chunk_store().add_documents([Document(page_content="blanket", metadata={"chat_id": "a"})], ids=["a:1"])
    execute("UPDATE rag_chunks SET search_words = NULL")
    with rag_db.get_vector_engine().connect() as upload:
        upload.execute(sqlalchemy.text("UPDATE rag_chunks SET content = 'changed'"))
        filling = threading.Thread(target=rag_db.fill_search_words)
        filling.start()
        filling.join(0.5)
        upload.rollback()
    filling.join(5)
    assert execute("SELECT search_words FROM rag_chunks").scalar() == ["blanket"]


def test_filling_gives_up_when_a_row_stays_locked(pg_vector_db, fake_rag_embeddings, monkeypatch):
    monkeypatch.setattr(rag_db, "LOCK_TIMEOUT", "200ms")
    rag_db.get_chunk_store().add_documents([Document(page_content="blanket", metadata={"chat_id": "a"})], ids=["a:1"])
    execute("UPDATE rag_chunks SET search_words = NULL")
    with rag_db.get_vector_engine().connect() as stuck:
        stuck.execute(sqlalchemy.text("UPDATE rag_chunks SET content = 'changed'"))
        release = threading.Timer(3, stuck.rollback)
        release.start()
        try:
            with pytest.raises(sqlalchemy.exc.OperationalError, match="lock timeout"):
                rag_db.fill_search_words()
        finally:
            release.cancel()
    rag_db.fill_search_words()
    assert execute("SELECT search_words FROM rag_chunks").scalar() == ["blanket"]


@pytest.mark.parametrize("word, stem", [
    ("መመለስ", "መለሰ"), ("ትመልሳላችሁ", "መለሰ"), ("እንደጀርመን", "ጀረመ"), ("ለጀርመን", "ጀረመ"), ("ስለጀርመን", "ጀረመ"),
])
def test_search_words_include_amharic_words_without_beginnings_and_endings(pg_vector_db, word, stem):
    assert stem in execute(f"SELECT rag_search_words('{word}')").scalar()
