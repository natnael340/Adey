import re
from dataclasses import dataclass

import sqlalchemy

from adey_apps.rag.db import CHUNK_TABLE, get_chunk_store, get_vector_engine
from adey_apps.rag.models import Resource
from adey_apps.rag.translation import needs_english, question_in_english

DENSE_TOP_K = 20
MIN_SIMILARITY = 0.3
MAX_QUERY = 1000  # characters read by the word searches, which take longer with every word
MAX_CODES = 50
MAX_FUZZY_WORDS = 50  # comparing every word of a pasted page takes seconds, and it has enough exact words


@dataclass(frozen=True)
class Chunk:
    id: str
    text: str
    metadata: dict


def possible_codes(question: str) -> list[str]:
    """Letters and digits that stand next to each other, joined: "price of KB 204" may mean the code kb204."""
    parts = re.findall(r"[a-z]+|[0-9]+", question.lower())
    joined = ("".join(parts[i:i + size]) for size in range(2, 6) for i in range(len(parts) - size + 1))
    return list(dict.fromkeys(code for code in joined if not code.isalpha() and not code.isdigit()))[:MAX_CODES]


def public_versions(chat_id: str) -> list[str]:
    """File versions customers may see. Read on every search, so marking a document internal needs no rebuild."""
    resources = Resource.objects.filter(chat__identifier=chat_id, is_internal=False)
    # both versions of a replaced file: only one of them is in the index at any time
    versions = {version for pair in resources.values_list("version", "live_version") for version in pair if version}
    return [str(version) for version in versions]


def dense_search(chat_id: str, query: str, k: int, versions: list[str]) -> list[Chunk]:
    docs = get_chunk_store().similarity_search(
        # no hybrid config: the library would also run its own keyword search and cache the first query on the shared config
        query, k=k, filter={"chat_id": chat_id, "version": {"$in": versions}}, hybrid_search_config=None
    )
    return [Chunk(d.id, d.page_content, dict(d.metadata)) for d in docs]


def _run(sql: str, **params) -> list[Chunk]:
    with get_vector_engine().connect() as connection:
        rows = connection.execute(sqlalchemy.text(sql), params).all()
    return [Chunk(r[0], r[1], {**(r[2] or {}), "chat_id": r[3]}) for r in rows]


def code_search(chat_id: str, query: str, k: int, versions: list[str]) -> list[Chunk]:
    """Passages with a code from the question, the longest code first: KB-204-WHT before KB-204."""
    return _run(
        f"""
        SELECT langchain_id, content, langchain_metadata, chat_id FROM {CHUNK_TABLE}
        WHERE chat_id = :chat_id AND langchain_metadata->>'version' = ANY(:versions) AND search_words && :codes
        ORDER BY (SELECT max(length(word)) FROM unnest(search_words) word WHERE word = ANY(:codes)) DESC, langchain_id
        LIMIT :k
        """,
        chat_id=chat_id, versions=versions, codes=possible_codes(query[:MAX_QUERY]), k=k,
    )


def keyword_search(chat_id: str, query: str, k: int, versions: list[str]) -> list[Chunk]:
    """Passages sharing the rarest words with the question, where a word may also be another form or misspelled."""
    # shortcut: reads every word of the bot on each search, fine up to some thousand passages, then keep a word table per bot
    return _run(
        f"""
        WITH passages AS MATERIALIZED (
            SELECT langchain_id, search_words FROM {CHUNK_TABLE}
            WHERE chat_id = :chat_id AND langchain_metadata->>'version' = ANY(:versions)
        ), vocabulary AS MATERIALIZED (
            SELECT DISTINCT word FROM passages, unnest(search_words) word
        ), asked AS MATERIALIZED (
            SELECT word, word !~ '[0-9]' AND count(*) OVER () <= {MAX_FUZZY_WORDS} AS fuzzy
            FROM unnest(rag_search_words(:query)) word
        ), matches AS MATERIALIZED (
            SELECT * FROM (
                SELECT asked.word AS asked, vocabulary.word,
                    CASE WHEN asked.word = vocabulary.word THEN 1
                         WHEN vocabulary.word !~ '[0-9]' THEN similarity(asked.word, vocabulary.word)
                         ELSE 0 END AS closeness
                FROM asked JOIN vocabulary ON fuzzy OR asked.word = vocabulary.word
                OFFSET 0  -- compares each pair once instead of again for the filter
            ) compared WHERE closeness >= {MIN_SIMILARITY}
        ), found AS (
            SELECT langchain_id, asked, max(closeness) AS closeness, count(*) OVER (PARTITION BY asked) AS passages
            FROM passages, unnest(search_words) word JOIN matches USING (word)
            GROUP BY langchain_id, asked
        ), scores AS (
            SELECT langchain_id, sum(closeness * ln(1 + (SELECT count(*) FROM passages)::float / passages)) AS score
            FROM found GROUP BY langchain_id ORDER BY score DESC, langchain_id LIMIT :k
        )
        SELECT langchain_id, content, langchain_metadata, chat_id
        FROM scores JOIN {CHUNK_TABLE} USING (langchain_id) ORDER BY score DESC, langchain_id
        """,
        chat_id=chat_id, versions=versions, query=query[:MAX_QUERY], k=k,
    )


# k is small because each list has only 20 passages: with the usual 60, far down both lists beats first in one
def rrf_fuse(*rankings: list[Chunk], k: int = 5) -> list[Chunk]:
    scores: dict[str, float] = {}
    first_seen: dict[str, Chunk] = {}
    for ranking in rankings:
        for rank, chunk in enumerate(ranking, start=1):
            first_seen.setdefault(chunk.id, chunk)
            scores[chunk.id] = scores.get(chunk.id, 0.0) + 1.0 / (k + rank)
    return [first_seen[i] for i in sorted(scores, key=scores.get, reverse=True)]


def hybrid_search(chat_id: str, query: str, k: int = DENSE_TOP_K, translated: str = "") -> list[Chunk]:
    """translated: the query in another language, if the caller has it, to search by meaning when query is Amharic."""
    versions = public_versions(chat_id)
    if not versions:
        return []
    meaning = (translated or question_in_english(query)) if needs_english(query) else query
    return rrf_fuse(
        dense_search(chat_id, meaning, k, versions),
        keyword_search(chat_id, query, k, versions),
        code_search(chat_id, query, k, versions),
    )[:k]
