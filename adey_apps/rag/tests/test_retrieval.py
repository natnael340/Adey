import pytest
from django.core.files.base import ContentFile
from langchain_core.documents import Document

from adey_apps.rag import db as rag_db
from adey_apps.rag.ingest import index_chat
from adey_apps.rag.retrieval import Chunk, dense_search, hybrid_search, keyword_query, keyword_search, rrf_fuse


@pytest.mark.parametrize("question, expected", [
    ("What's the price of PA-4471?", "what | the | price | of | pa | 4471"),
    ("C++ & 'price'?! :*", "price"),
    ("???", ""),
    ("🙂🙂", ""),
    ("ዋጋው ስንት ነው", "ዋጋው | ስንት | ነው"),
])
def test_keyword_query_tokenizes_safely(question, expected):
    assert keyword_query(question) == expected


def test_rrf_fuse_rewards_chunks_found_by_both():
    a, b, c = (Chunk(id=i, text=i, metadata={}) for i in "abc")
    assert [x.id for x in rrf_fuse([a, b], [c, b])] == ["b", "a", "c"]


def add_chunks(chat_id, texts, version="v1"):
    rag_db.get_chunk_store().add_documents(
        [Document(page_content=t, metadata={"chat_id": chat_id, "version": version}) for t in texts],
        ids=[f"{chat_id}:{version}:{i}" for i in range(len(texts))],
    )


@pytest.fixture
def indexed(pg_vector_db, fake_rag_embeddings, chat_factory, resource_factory):
    def build(*texts, chat=None):
        chat = chat or chat_factory()
        resources = [resource_factory(chat=chat, document_type="TXT", document=ContentFile(t.encode(), name="f.txt"))
                     for t in texts]
        index_chat(chat)
        return chat, resources
    return build


def found(chat, query):
    return {c.text.split("\n\n")[1] for c in hybrid_search(str(chat.identifier), query)}


def test_hybrid_search_ranks_exact_term_first(indexed):
    chat, _ = indexed("We print mugs.", "Order code PA-4471 ships in 2 days.", "Contact us anytime.")
    assert "PA-4471" in hybrid_search(str(chat.identifier), "when does PA-4471 arrive", k=3)[0].text


def test_hybrid_search_never_crosses_bots(indexed, chat_factory):
    indexed("Bot A secret price list PA-4471.")
    b, _ = indexed("Bot B shipping policy.")
    assert found(b, "PA-4471 secret price list") == {"Bot B shipping policy."}
    assert found(chat_factory(), "PA-4471 secret price list") == set()


def test_marking_a_document_internal_hides_it_without_a_rebuild(indexed):
    chat, [margins, _] = indexed("Margin 40%.", "Open 9-5.")
    assert found(chat, "margin") == {"Margin 40%.", "Open 9-5."}
    margins.is_internal = True
    margins.save()
    assert found(chat, "margin") == {"Open 9-5."}


def test_no_public_documents_means_nothing_is_searched(indexed):
    chat, [margins] = indexed("Margin 40%.")
    margins.is_internal = True
    margins.save()
    assert hybrid_search(str(chat.identifier), "margin") == []


def test_reuploading_under_the_same_name_does_not_revive_old_passages(indexed, resource_factory):
    chat, [notes] = indexed("Margin 40%.")
    slug = notes.slug
    notes.delete()
    resource_factory(chat=chat, slug=slug, document_type="TXT", document=ContentFile(b"Open 9-5.", name="f.txt"))
    assert found(chat, "margin") == set()


def test_replacing_the_file_hides_the_old_passages_until_rebuilt(indexed):
    chat, [notes] = indexed("Margin 40%.")
    notes.document = ContentFile(b"Open 9-5.", name="f.txt")
    notes.save()
    assert found(chat, "margin") == set()
    index_chat(chat)
    assert found(chat, "margin") == {"Open 9-5."}


def test_chunks_without_a_version_are_never_returned(pg_vector_db, fake_rag_embeddings, chat, resource_factory):
    resource_factory(chat=chat)
    chat_id = str(chat.identifier)
    rag_db.get_chunk_store().add_documents([Document(page_content="Margin 40%.", metadata={"chat_id": chat_id})], ids=["old"])
    assert hybrid_search(chat_id, "margin") == []


def test_keyword_search_handles_hostile_input(pg_vector_db):
    assert keyword_search("a", "'); DROP TABLE rag_chunks; -- & | !", k=5, versions=["v1"]) == []


def test_dense_search_does_not_touch_store_search_config(pg_vector_db, fake_rag_embeddings):
    add_chunks("a", ["We print mugs.", "Shipping takes 3 days."])
    dense_search("a", "mugs", k=2, versions=["v1"])
    dense_search("a", "shipping", k=2, versions=["v1"])
    config = rag_db.get_chunk_store()._PGVectorStore__vs.hybrid_search_config
    assert config.fts_query == ""
    assert len(dense_search("a", "mugs", k=1, versions=["v1"])) == 1
