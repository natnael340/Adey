import pytest
from django.core.files.base import ContentFile
from langchain_core.documents import Document

from adey_apps.rag import db as rag_db
from adey_apps.rag.ingest import index_chat
from adey_apps.rag.retrieval import Chunk, code_search, dense_search, hybrid_search, keyword_search, possible_codes, public_versions, rrf_fuse


@pytest.mark.parametrize("question, expected", [
    ("of KB 204?", ["kb204", "ofkb204"]),
    ("mug-11 wht", ["mug11", "11wht", "mug11wht"]),
    ("how much is it", []),
    ("12 50", []),
    ("🙂🙂 ???", []),
])
def test_possible_codes_joins_neighbouring_letters_and_digits(question, expected):
    assert possible_codes(question) == expected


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


def test_replaced_file_answers_from_the_old_passages_until_rebuilt(indexed):
    chat, [notes] = indexed("Margin 40%.")
    notes.document = ContentFile(b"Open 9-5.", name="f.txt")
    notes.save()
    assert found(chat, "margin") == {"Margin 40%."}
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


def best(question, *texts, chat_id="a"):
    add_chunks(chat_id, texts)
    return [c.text for c in keyword_search(chat_id, question, k=20, versions=["v1"])]


@pytest.mark.parametrize("question, passage, others", [
    # another form of the word
    ("returning a parcel", "You can return it in 14 days.", ["We ship on Monday.", "Mugs are ceramic."]),
    ("do kiedy mogę oddać bluzę", "Bluzy szyjemy z bawełny.", ["Wysyłamy w poniedziałek.", "Kubki są z porcelany."]),
    ("እስከ መቼ ትመልሳላችሁ", "ዕቃ መመለስ ይቻላል።", ["ሰኞ እንልካለን።", "ኩባያው ሸክላ ነው።"]),
    ("ለጀርመን", "ወደ ጀርመን 39 ዝሎቲ", ["ሰኞ እንልካለን።", "ኩባያው ሸክላ ነው።"]),
    # another spelling
    ("grey cups", "A gray cup.", ["We ship on Monday.", "Spoons are wooden."]),
    ("zolty recznik", "Żółty ręcznik.", ["Wysyłamy w poniedziałek.", "Kubki są z porcelany."]),
    ("የጸሀይ", "የፀሐይ ፋኖስ", ["ሰኞ እንልካለን።", "ኩባያው ሸክላ ነው።"]),
    ("menu del cafe", "Café en grano", ["Enviamos el lunes.", "Tazas."]),
    ("قهوة", "قَهْوَة عربية", ["كوب", "ملعقة"]),
    # a typo
    ("blnaket", "A wool blanket.", ["We ship on Monday.", "Mugs are ceramic."]),
    ("poduzska", "Poduszka z pianki.", ["Wysyłamy w poniedziałek.", "Kubki są z porcelany."]),
    ("ዋስተና", "የዕቃ ዋስትና", ["ሰኞ እንልካለን።", "ኩባያው ሸክላ ነው።"]),
])
def test_keyword_search_matches_forms_spellings_and_typos(pg_vector_db, fake_rag_embeddings, question, passage, others):
    assert best(question, *others, passage)[0] == passage


@pytest.mark.parametrize("question", [
    "PA-4471", "price of pa4471", "PA 4471 please", "PA\u20114471", "ile kosztuje Pa_4471?", "የPA-4471ን ዋጋ",
])
def test_a_code_finds_its_passage_first_and_not_its_neighbour(indexed, mocker, question):
    mocker.patch("adey_apps.rag.translation.to_english", side_effect=lambda texts, **_: texts)
    chat, _ = indexed(
        "Code PA-4472 costs 10.", "Code PA-4471 costs 20.", "Code PA-4417 costs 30.", "Code PB-4471 costs 40.",
        "We sell 4471 kinds of cups.", "What is the price, please?",
    )
    versions = public_versions(str(chat.identifier))
    assert [c.text.split("\n\n")[1] for c in code_search(str(chat.identifier), question, 20, versions)] == ["Code PA-4471 costs 20."]
    assert "PA-4471" in hybrid_search(str(chat.identifier), question)[0].text


def test_a_word_with_digits_never_matches_approximately(pg_vector_db, fake_rag_embeddings):
    assert best("44712", "Item 44713", "Item 4471") == []


def test_an_exact_name_beats_a_similar_one(pg_vector_db, fake_rag_embeddings):
    # Aurora is in many passages and Aurorka in one, so Aurorka is the rarer word
    texts = ["Aurorka lamp", *(f"Aurora pot {n}" for n in range(8)), *(f"Other thing {n}" for n in range(20))]
    assert best("aurora", *texts)[-1] == "Aurorka lamp"


@pytest.mark.parametrize("question", ["", "???", "🙂🙂", "'); DROP TABLE rag_chunks; -- & | ! %s :x"])
def test_odd_questions_are_harmless(pg_vector_db, fake_rag_embeddings, question):
    assert best(question, "We print mugs.") == []


def test_a_pasted_page_still_finds_exact_words(pg_vector_db, fake_rag_embeddings):
    page = " ".join(f"word{'abcdefghij'[n % 10]}{'klmnopqrst'[n // 10]}" for n in range(100))
    assert best(f"{page} blanket", "We print mugs.", "A wool blanket.") == ["A wool blanket."]


def test_first_in_one_list_beats_far_down_in_both():
    lists = [[Chunk(id=i, text=i, metadata={}) for i in ids] for ids in ("abcdefghijx", "klmnopqrstx")]
    assert {c.id for c in rrf_fuse(*lists)[:2]} == {"a", "k"}


@pytest.mark.parametrize("question, translated, dense_query", [
    ("price of a mug", "", "price of a mug"),
    ("ile kosztuje kubek", "price of a mug", "ile kosztuje kubek"),
    ("የኩባያ ዋጋ", "", "English: የኩባያ ዋጋ"),
    ("የኩባያ ዋጋ", "price of a mug", "price of a mug"),
])
def test_amharic_questions_are_searched_by_meaning_in_english(
    db, chat, resource_factory, mocker, question, translated, dense_query
):
    resource_factory(chat=chat)
    mocker.patch("adey_apps.rag.translation.to_english", side_effect=lambda texts, **_: [f"English: {t}" for t in texts])
    searches = [mocker.patch(f"adey_apps.rag.retrieval.{n}_search", return_value=[]) for n in ("dense", "keyword", "code")]
    hybrid_search(str(chat.identifier), question, translated=translated)
    assert [s.call_args.args[1] for s in searches] == [dense_query, question, question]


def test_a_failed_translation_still_searches(pg_vector_db, fake_rag_embeddings, indexed, mocker):
    chat, _ = indexed("Mug KB-204.")
    mocker.patch("adey_apps.rag.translation.to_english", side_effect=RuntimeError("openai down"))
    assert found(chat, "የKB-204 ዋጋ") == {"Mug KB-204."}


@pytest.mark.parametrize("search", [code_search, keyword_search])
def test_word_searches_stay_in_the_bot_and_its_allowed_versions(pg_vector_db, fake_rag_embeddings, search):
    add_chunks("a", ["KB-204 blanket"])
    add_chunks("a", ["KB-204 supplier cost"], version="hidden")
    add_chunks("b", ["KB-204 of another shop"])
    assert [c.text for c in search("a", "KB-204 blanket", 20, ["v1"])] == ["KB-204 blanket"]
    assert search("a", "KB-204 blanket", 20, []) == []


def test_the_longest_matching_code_comes_first(pg_vector_db, fake_rag_embeddings):
    add_chunks("a", ["Code KB-204, plain.", "KB-204, 204-WHT and KB-204-BLK", "Code KB-204-WHT, white."])
    assert code_search("a", "price of KB-204-WHT", 20, ["v1"])[0].text == "Code KB-204-WHT, white."


def test_a_pasted_list_of_codes_is_cut(mocker):
    run = mocker.patch("adey_apps.rag.retrieval._run", return_value=[])
    pasted = "KB-204 " + " ".join(f"XY-{n}" for n in range(5000))
    code_search("a", pasted, 20, ["v1"])
    keyword_search("a", pasted, 20, ["v1"])
    codes, words = run.call_args_list
    assert "kb204" in codes.kwargs["codes"] and len(codes.kwargs["codes"]) == 50
    assert len(words.kwargs["query"]) == 1000
