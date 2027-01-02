"""
Shared Postgres resources for the RAG chunk store.

Each is created lazily once per process, so websocket connections, requests and
Celery tasks all reuse the same small pools instead of opening their own.
The SSL mode comes from PG_VECTOR_DB_URL itself (e.g. ``?sslmode=require``).
"""
import json
from functools import lru_cache

import sqlalchemy
from django.conf import settings
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings as RagOpenAIEmbeddings
from langchain_postgres import Column, PGEngine, PGVectorStore
from langchain_postgres.v2.hybrid_search_config import HybridSearchConfig

RAG_EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIMENSIONS = 1536
CHUNK_TABLE = "rag_chunks"
TSV_LANG = "pg_catalog.simple"
LOCK_TIMEOUT = "5s"
STAGED = "staged"  # version of passages that wait for the rest of their document; no search asks for it


def _amharic_letters() -> tuple[str, str]:
    """Letters to replace, and their replacements, so forms and spellings of a word look the same."""
    # Each row of eight code points is one consonant with its vowels, and word forms change the vowels.
    letters = {chr(c): chr(c & ~7) for c in range(0x1200, 0x135B)}
    # Consonants that sound the same, and the "w" rows (ቋ, ኳ, ጓ), which have their own code points.
    same = dict(zip("ሐኀኸሠዐፀቈቘኈኰዀጐ", "ሀሀሀሰአጸቀቐሀከሀገ"))
    letters = {c: same.get(base, base) for c, base in letters.items()}
    letters = {c: base for c, base in letters.items() if c != base}
    return "".join(letters), "".join(letters.values())


# A passage's words in a form that spelling variants share. Codes are kept whole ("kb204") and in parts ("kb", "204"),
# so KB-204, kb204 and "KB 204" all meet. The trigger also fills rows that an older backend adds.
# Changing the function does not change stored words: set search_words to NULL in a migration to fill them again.
SEARCH_WORDS_SQL = r"""
CREATE OR REPLACE FUNCTION rag_search_words(content text) RETURNS text[] LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT coalesce(array_agg(DISTINCT word COLLATE "C"), '{}') FROM (
        SELECT translate(
            -- accents and Arabic vowel marks
            regexp_replace(normalize(lower(content), NFKD), '[\u0300-\u036f\u064b-\u065f\u0670]', '', 'g'),
            'łßøđىة', 'lsodيه'
        ) AS bare
    ) accents, LATERAL (
        SELECT CASE WHEN bare ~ '[\u1200-\u135a]' THEN translate(bare, '%s', '%s') ELSE bare END AS plain
    ) letters, LATERAL (
        SELECT (regexp_matches(plain, '[a-z]+|[0-9]+|(?:(?![a-z])[[:alpha:]])+', 'g'))[1] AS word
        UNION ALL
        SELECT regexp_replace(code, '[^a-z0-9]', '', 'g')
        FROM (SELECT (regexp_matches(plain, '[a-z0-9]+(?:[-_.\u2010-\u2015][a-z0-9]+)*', 'g'))[1] AS code) codes
        WHERE code ~ '[a-z]' AND code ~ '[0-9]'
        UNION ALL
        -- Amharic words also without the usual beginnings and endings: መመለስ and ትመልሳላችሁ share one
        SELECT (regexp_match(amharic[1],
            '^(?:የ|በ|ለ|ከ|ወ|ሰለ|አነደ)?(?:መ|ተ|የ|አ|ነ)?([\u1200-\u135a]{2,}?)(?:ለቸሀ|ቸሀ|ወቸ|ቸ|ለሀ|ሀ)?(?:ነ|ወ|መ|የ)?$'))[1]
        FROM regexp_matches(plain, '[\u1200-\u135a]{3,}', 'g') amharic
    ) words
    WHERE word IS NOT NULL
$$;
CREATE OR REPLACE FUNCTION rag_fill_search_words() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.search_words := public.rag_search_words(NEW.content);
    RETURN NEW;
END
$$
""" % _amharic_letters()


def _sqlalchemy_url(url: str) -> str:
    # SQLAlchemy 2 only accepts the "postgresql" scheme.
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://"):]
    return url


@lru_cache(maxsize=None)
def get_vector_engine() -> sqlalchemy.engine.Engine:
    engine = sqlalchemy.create_engine(
        _sqlalchemy_url(settings.PG_VECTOR_DB_URL),
        pool_size=settings.PG_VECTOR_POOL_SIZE,
        max_overflow=settings.PG_VECTOR_POOL_MAX_OVERFLOW,
        pool_pre_ping=True,
        pool_recycle=300,
    )
    with engine.begin() as connection:
        connection.execute(sqlalchemy.text("CREATE EXTENSION IF NOT EXISTS vector"))
    return engine


def _async_url(url: str) -> str:
    for scheme in ("postgres://", "postgresql://"):
        if url.startswith(scheme):
            return "postgresql+psycopg://" + url[len(scheme):]
    return url


@lru_cache(maxsize=1)
def get_rag_embeddings() -> Embeddings:
    return RagOpenAIEmbeddings(model=RAG_EMBEDDING_MODEL)


# Must stay lazy: never create at import or before a Celery fork (PGEngine's loop thread doesn't survive fork).
@lru_cache(maxsize=1)
def get_pg_engine() -> PGEngine:
    return PGEngine.from_connection_string(
        _async_url(settings.PG_VECTOR_DB_URL),
        pool_size=settings.PG_VECTOR_POOL_SIZE,
        max_overflow=settings.PG_VECTOR_POOL_MAX_OVERFLOW,
        pool_pre_ping=True,
        pool_recycle=300,
        # no server-side prepared statements: transaction-mode poolers (PgBouncer, Neon pooled) don't support them
        connect_args={"prepare_threshold": None},
    )


def chunk_search_config() -> HybridSearchConfig:
    # tsv_column must be explicit: the store only fills the tsvector column on insert when it is set.
    return HybridSearchConfig(
        tsv_column="content_tsv", tsv_lang=TSV_LANG
    )


def create_chunk_table(engine: PGEngine) -> None:
    with get_vector_engine().begin() as connection:
        exists = connection.execute(
            sqlalchemy.text(f"SELECT to_regclass('public.{CHUNK_TABLE}')")
        ).scalar_one_or_none()
    if exists is None:
        engine.init_vectorstore_table(
            CHUNK_TABLE,
            EMBEDDING_DIMENSIONS,
            id_column=Column("langchain_id", "TEXT"),
            metadata_columns=[Column("chat_id", "TEXT", nullable=False)],
            hybrid_search_config=chunk_search_config(),
        )
    with get_vector_engine().begin() as connection:
        # these changes block the table for a moment: give up rather than queue searches behind a long transaction
        connection.execute(sqlalchemy.text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
        connection.execute(sqlalchemy.text(
            f"CREATE INDEX IF NOT EXISTS {CHUNK_TABLE}_content_tsv_idx ON {CHUNK_TABLE} USING GIN (content_tsv)"
        ))
        connection.execute(sqlalchemy.text(
            f"CREATE INDEX IF NOT EXISTS {CHUNK_TABLE}_chat_id_idx ON {CHUNK_TABLE} (chat_id)"
        ))
        connection.execute(sqlalchemy.text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
        connection.exec_driver_sql(SEARCH_WORDS_SQL)
        connection.execute(sqlalchemy.text(f"ALTER TABLE {CHUNK_TABLE} ADD COLUMN IF NOT EXISTS search_words text[]"))
        connection.execute(sqlalchemy.text(
            f"CREATE OR REPLACE TRIGGER {CHUNK_TABLE}_search_words BEFORE INSERT OR UPDATE OF content ON {CHUNK_TABLE}"
            " FOR EACH ROW EXECUTE FUNCTION rag_fill_search_words()"
        ))


def fill_search_words(batch: int = 500) -> None:
    """Fill rows from before the column existed, a batch at a time so searches and uploads keep working."""
    def fill(limit: int, locked: str = "") -> int:
        with get_vector_engine().begin() as connection:
            connection.execute(sqlalchemy.text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
            return connection.execute(sqlalchemy.text(f"""
                UPDATE {CHUNK_TABLE} SET search_words = rag_search_words(content) WHERE langchain_id IN (
                    SELECT langchain_id FROM {CHUNK_TABLE} WHERE search_words IS NULL LIMIT :limit FOR UPDATE {locked}
                )
            """), {"limit": limit}).rowcount

    while fill(batch, "SKIP LOCKED"):
        pass
    # Uploads fill the rows they had locked, unless they failed. One at a time, so waiting here can't deadlock with one.
    while fill(1):
        pass


@lru_cache(maxsize=1)
def get_chunk_store() -> PGVectorStore:
    return PGVectorStore.create_sync(
        engine=get_pg_engine(),
        embedding_service=get_rag_embeddings(),
        table_name=CHUNK_TABLE,
        id_column="langchain_id",
        metadata_columns=["chat_id"],
        hybrid_search_config=chunk_search_config(),
    )


def stage_chunks(chunks: list[Document]) -> None:
    """Save passages where no search sees them yet, each embedded by its English translation when it has one."""
    vectors = get_rag_embeddings().embed_documents([c.metadata.get("english", c.page_content) for c in chunks])
    # never overwrite: a stored passage may be live by now, if this build is outdated
    sql = sqlalchemy.text(f"""
        INSERT INTO {CHUNK_TABLE} (langchain_id, chat_id, content, embedding, content_tsv, langchain_metadata)
        VALUES (:id, :chat_id, :content, CAST(:vector AS vector), to_tsvector('{TSV_LANG}', :content), CAST(:metadata AS json))
        ON CONFLICT (langchain_id) DO NOTHING
    """)
    with get_vector_engine().begin() as connection:
        connection.execute(sql, [
            {"id": c.metadata["chunk_id"], "chat_id": c.metadata["chat_id"], "content": c.page_content,
             "vector": "[" + ",".join(f"{x:.9g}" for x in vector) + "]", "metadata": json.dumps({**c.metadata, "version": STAGED})}
            for c, vector in zip(chunks, vectors)
        ])


def stored_english(chat_id: str) -> dict[str, str]:
    """English translations of a bot's passages, by passage."""
    sql = sqlalchemy.text(
        f"SELECT content, langchain_metadata->>'english' FROM {CHUNK_TABLE}"
        " WHERE chat_id = :chat_id AND langchain_metadata->>'english' IS NOT NULL"
    )
    with get_vector_engine().connect() as connection:
        return {content: english for content, english in connection.execute(sql, {"chat_id": chat_id})}


def stored_chunk_ids(chat_id: str, slug: str) -> set[str]:
    sql = f"SELECT langchain_id FROM {CHUNK_TABLE} WHERE chat_id = :chat_id AND langchain_metadata->>'resource' = :slug"
    with get_vector_engine().connect() as connection:
        return set(connection.execute(sqlalchemy.text(sql), {"chat_id": chat_id, "slug": slug}).scalars())


def is_indexed(chat_id: str, version: str) -> bool:
    sql = (f"SELECT EXISTS (SELECT FROM {CHUNK_TABLE}"
           " WHERE chat_id = :chat_id AND langchain_metadata->>'version' = :version)")
    with get_vector_engine().connect() as connection:
        return connection.execute(sqlalchemy.text(sql), {"chat_id": chat_id, "version": version}).scalar()


def swap_chunks(chat_id: str, slug: str, versions: list[str], metadata: dict[str, dict]) -> None:
    """Make these stored passages the document, in one step: a search sees all of the old ones or all of the new ones."""
    ids = list(metadata)
    with get_vector_engine().begin() as connection:
        connection.execute(sqlalchemy.text(f"""
            DELETE FROM {CHUNK_TABLE} WHERE chat_id = :chat_id AND NOT (langchain_id = ANY(:ids))
            AND (langchain_metadata->>'resource' = :slug OR langchain_metadata->>'version' = ANY(:versions))
        """), {"chat_id": chat_id, "slug": slug, "versions": versions, "ids": ids})
        # merged, to keep the stored translation
        found = connection.execute(sqlalchemy.text(f"""
            UPDATE {CHUNK_TABLE} SET langchain_metadata = (langchain_metadata::jsonb || new.metadata::jsonb)::json
            FROM unnest(CAST(:ids AS text[]), CAST(:metadata AS text[])) AS new(id, metadata) WHERE langchain_id = new.id
        """), {"ids": ids, "metadata": [json.dumps(m) for m in metadata.values()]}).rowcount
        if found != len(ids):
            raise RuntimeError(f"{len(ids) - found} passages of {slug} are missing")


def delete_document_chunks(chat_id: str, slug: str) -> None:
    sql = f"DELETE FROM {CHUNK_TABLE} WHERE chat_id = :chat_id AND langchain_metadata->>'resource' = :slug"
    with get_vector_engine().begin() as connection:
        connection.execute(sqlalchemy.text(sql), {"chat_id": chat_id, "slug": slug})


def delete_other_documents(chat_id: str, keep_slugs: list[str]) -> None:
    sql = (f"DELETE FROM {CHUNK_TABLE} WHERE chat_id = :chat_id"
           " AND NOT (coalesce(langchain_metadata->>'resource', '') = ANY(:slugs))")
    with get_vector_engine().begin() as connection:
        connection.execute(sqlalchemy.text(sql), {"chat_id": chat_id, "slugs": keep_slugs})
