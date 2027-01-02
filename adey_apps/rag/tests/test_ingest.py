import pytest
from django.core.files.base import ContentFile
from django.core.management import CommandError, call_command

from adey_apps.rag import db as rag_db
from adey_apps.rag.retrieval import hybrid_search
from adey_apps.rag.ingest import find_internal_hint, index_chat, load_resource, split_documents, split_table, strip_internal
from adey_apps.rag.utils import clean_text


def test_clean_text_keeps_punctuation_and_non_latin():
    text = "Price: $20 — email help@adey.et  \n\n\n\nሰላም   ዓለም"
    assert clean_text(text) == "Price: $20 — email help@adey.et\n\nሰላም ዓለም"


def test_clean_text_keeps_tabs_between_columns():
    assert clean_text("plan\tprice\nBasic\t$10") == "plan\tprice\nBasic\t$10"


def test_load_resource_reads_text_through_storage(db, resource_factory):
    resource = resource_factory(name="FAQ", document_type="TXT",
                                document=ContentFile(b"Shipping takes 3 days.", name="faq.txt"))
    [doc] = load_resource(resource)
    assert doc.page_content == "Shipping takes 3 days."
    assert doc.metadata == {"chat_id": str(resource.chat.identifier), "title": "FAQ",
                            "resource": resource.slug, "version": str(resource.version), "type": "TXT", "page": None}


def test_split_documents_prefixes_markdown_section_path(db, resource_factory):
    md = b"# Returns\n## Window\nYou can return items within 30 days."
    resource = resource_factory(name="Policy", document_type="MD", document=ContentFile(md, name="p.md"))
    [chunk] = split_documents(load_resource(resource))
    assert chunk.page_content.startswith("Policy › Returns › Window\n\n")
    assert "30 days" in chunk.page_content
    assert chunk.metadata["chunk_id"].startswith(f"{resource.chat.identifier}:{resource.slug}:")


def test_split_documents_turns_html_into_markdown_sections_and_tables(db, resource_factory):
    html = (b"<html><head><style>p{color:red}</style><script>track()</script></head><body>"
            b"<h1>Pricing</h1><h2>Plans</h2><p>Billed monthly.</p>"
            b"<table><tr><th>Plan</th><th>Price</th></tr><tr><td>Gold</td><td>450</td></tr></table></body></html>")
    resource = resource_factory(name="Site", document_type="HTML", document=ContentFile(html, name="s.html"))
    chunks = [c.page_content for c in split_documents(load_resource(resource))]
    assert all(c.startswith("Site › Pricing › Plans\n\n") for c in chunks)
    assert any("Billed monthly." in c for c in chunks)
    assert any("| Plan | Price |\n| --- | --- |\n| Gold | 450 |" in c for c in chunks)
    assert not any("track()" in c or "color:red" in c for c in chunks)


def test_load_resource_pretty_prints_json(db, resource_factory):
    resource = resource_factory(name="Hours", document_type="JSON",
                                document=ContentFile('{"open":"9:00","days":["ሰኞ"]}'.encode(), name="h.json"))
    [doc] = load_resource(resource)
    assert doc.page_content == '{\n  "open": "9:00",\n  "days": [\n    "ሰኞ"\n  ]\n}'


def test_split_table_repeats_header_and_never_cuts_a_row():
    rows = [f"Plan {i},${i}0,{i} bots" for i in range(60)] + ["X" * 1200]
    chunks = split_table("plan,price,limit", rows, chunk_size=200)
    assert len(chunks) > 2
    assert all(c.startswith("plan,price,limit\n") and len(c) <= 200 for c in chunks[:-1])
    assert chunks[-1] == "plan,price,limit\n" + "X" * 1200
    body_rows = [r for c in chunks for r in c.split("\n")[1:]]
    assert body_rows == rows


def test_split_documents_repeats_csv_header_in_every_chunk(db, resource_factory):
    csv_bytes = ("plan,price,note\n" + "".join(f'Plan {i},${i}0,"fits, {i} bots"\n' for i in range(80))).encode()
    resource = resource_factory(name="Pricing", document_type="CSV", document=ContentFile(csv_bytes, name="p.csv"))
    chunks = split_documents(load_resource(resource))
    assert len(chunks) > 1
    for chunk in chunks:
        assert chunk.page_content.startswith("Pricing\n\nplan,price,note\n")
    assert '"fits, 79 bots"' in chunks[-1].page_content


def test_split_documents_keeps_markdown_table_header_and_prose_apart(db, resource_factory):
    table = "| Plan | Price |\n| --- | --- |\n" + "".join(f"| Plan {i} | ${i}0 |\n" for i in range(80))
    md = f"# Pricing\nOur plans are billed monthly.\n\n{table}\nPrices include VAT.".encode()
    resource = resource_factory(name="Site", document_type="MD", document=ContentFile(md, name="s.md"))
    chunks = [c.page_content for c in split_documents(load_resource(resource))]
    table_chunks = [c for c in chunks if "| Plan 1 |" in c or "| Plan 79 |" in c]
    assert len(table_chunks) > 1
    assert all("| Plan | Price |\n| --- | --- |\n" in c for c in table_chunks)
    assert not any("billed monthly" in c for c in table_chunks)
    assert any("billed monthly" in c for c in chunks) and any("include VAT" in c for c in chunks)


def test_index_chat_is_idempotent_and_drops_removed_resources(pg_vector_db, fake_rag_embeddings, chat, resource_factory):
    keep = resource_factory(chat=chat, document_type="TXT", document=ContentFile(b"keep me", name="a.txt"))
    gone = resource_factory(chat=chat, document_type="TXT", document=ContentFile(b"remove me", name="b.txt"))
    assert index_chat(chat) == 2
    assert index_chat(chat) == 2
    gone.delete()
    assert index_chat(chat) == 1
    docs = rag_db.get_chunk_store().similarity_search("x", k=10, filter={"chat_id": str(chat.identifier)})
    assert [d.metadata["resource"] for d in docs] == [keep.slug]


def test_index_chat_leaves_index_untouched_when_a_resource_fails(db, mocker, chat, resource_factory):
    resource_factory(chat=chat)
    mocker.patch("adey_apps.rag.ingest.load_resource", side_effect=OSError("s3 down"))
    delete = mocker.patch("adey_apps.rag.ingest.delete_other_documents")
    with pytest.raises(OSError):
        index_chat(chat)
    delete.assert_not_called()


def test_reindex_chats_reports_failures_and_continues(db, mocker, capsys, chat_factory, resource_factory):
    bad, good = chat_factory(), chat_factory()
    resource_factory(chat=bad)
    resource_factory(chat=good)

    def fake_index(c):
        if c == bad:
            raise OSError("boom")
        return 3

    mocker.patch("adey_apps.rag.management.commands.reindex_chats.index_chat", side_effect=fake_index)
    with pytest.raises(CommandError):
        call_command("reindex_chats")
    out = capsys.readouterr().out
    assert f"{bad.slug}: FAILED boom" in out
    assert f"{good.slug}: 3 chunks" in out


def test_split_documents_splits_back_to_back_markdown_tables(db, resource_factory):
    md = b"# A\n| a | b |\n|---|---|\n| 1 | 2 |\n\n| c | d |\n|---|---|\n| 3 | 4 |"
    resource = resource_factory(name="T", document_type="MD", document=ContentFile(md, name="t.md"))
    chunks = [c.page_content for c in split_documents(load_resource(resource))]
    assert len(chunks) == 2
    first, second = chunks
    assert "| a | b |" in first and "| 1 | 2 |" in first and "| c | d |" not in first
    assert "\n\n| c | d |\n|---|---|\n" in second and "| 3 | 4 |" in second


def test_index_chat_keeps_old_index_when_embedding_fails(pg_vector_db, fake_rag_embeddings, mocker, chat, resource_factory):
    resource = resource_factory(chat=chat, document_type="TXT", document=ContentFile(b"keep me", name="a.txt"))
    index_chat(chat)
    resource.document = ContentFile(b"new text", name="a.txt")
    resource.save()
    mocker.patch("adey_apps.rag.ingest.stage_chunks", side_effect=RuntimeError("openai down"))
    with pytest.raises(RuntimeError):
        index_chat(chat)
    assert [c.text for c in hybrid_search(str(chat.identifier), "keep")] == [f"{resource.name}\n\nkeep me"]


def test_clean_text_normalizes_line_endings():
    assert clean_text("a  \r\nb\r\n\r\n\r\n\r\nc") == "a\nb\n\nc"
    assert clean_text("a\rb") == "a\nb"


@pytest.mark.parametrize("text, public", [
    ("Open 9-5. [internal]Margin 40%.[/internal] Call us.", "Open 9-5.  Call us."),
    ("a [INTERNAL] secret [ / Internal ] b", "a  b"),
    ("a\n[internal]\nsecret\n[/internal]\nb", "a\nb"),
    ("a [internal] secret, never closed", "a "),
    ("secret, opening marker lost [/internal] b", " b"),
    ("a [internal] secret [internal] secret [/internal] secret", "a "),
    ("Our internal medicine team [see page 2]", "Our internal medicine team [see page 2]"),
])
def test_strip_internal_hides_marked_text_and_fails_closed(text, public):
    assert strip_internal(text) == public


@pytest.mark.parametrize("document_type, content", [
    ("MD", r"Open 9-5. \[internal\]Margin\[/internal\] Call us."),
    ("MD", "Open 9-5. [**internal**]Margin[/**internal**] Call us."),
    ("MD", "Open 9-5. [~~in__ter__nal~~]Margin[/`internal`] Call us."),
    ("HTML", "Open 9-5. [<b>internal</b>]Margin[/<i>internal</i>] Call us."),
    ("JSON", r'{"a":"Open 9-5. [in\\ternal]Margin[/in\\ternal] Call us."}'),
    ("JSON", r'{"a":"Open 9-5. [in\nternal]Margin[/in\nternal] Call us."}'),
    ("MD", "Open 9-5. &#91;internal&#93;Margin&#91;/internal&#93; Call us."),
    ("TXT", "Open 9-5. [in\u200bternal\u2060]Margin[/\ufeffinternal] Call us."),
    ("TXT", "Open 9-5. ［ＩＮＴＥＲＮＡＬ］Margin［／internal］ Call us."),
    ("TXT", "Open 9-5. [internal note]Margin[/internal note] Call us."),
    ("TXT", "Open 9-5.\n[internal]Margin 40%.[/internal]\nCall us."),
    ("MD", "# Hours\nOpen 9-5.\n[internal]\n## Pricing notes\nMargin 40%.\n[/internal]\n# Contact\nCall us."),
    ("HTML", "<p>Open 9-5.</p><!-- [internal] --><p>Margin 40%.</p><!-- [/internal] --><p>Call us.</p>"),
    ("HTML", "<p>Open 9-5.</p><p>[<span>internal</span>]</p><p>Margin 40%.</p><p>[/<span>internal</span>]</p><p>Call us.</p>"),
    ("CSV", "topic,note\nhours,Open 9-5.\n[internal]\nmargin,Margin 40%.\n[/internal]\ncontact,Call us."),
    ("JSON", '{"a": "Open 9-5.", "b": "[internal]Margin 40%.[/internal]", "c": "Call us."}'),
])
def test_marked_part_is_left_out_of_every_text_format(db, resource_factory, document_type, content):
    resource = resource_factory(document_type=document_type, document=ContentFile(content.encode(), name="f"))
    text = "\n".join(c.page_content for c in split_documents(load_resource(resource)))
    assert "Open 9-5." in text and "Call us." in text
    assert "Margin" not in text and "Pricing notes" not in text and "internal" not in text.lower()


def make_pdf(*pages):
    """A real PDF, one list of lines per page. pypdf rebuilds the missing cross-reference table."""
    kids = " ".join(f"{10 + 2 * i} 0 R" for i in range(len(pages)))
    objects = ["1 0 obj <</Type /Catalog /Pages 2 0 R>> endobj",
               f"2 0 obj <</Type /Pages /Kids [{kids}] /Count {len(pages)}>> endobj",
               "3 0 obj <</Type /Font /Subtype /Type1 /BaseFont /Helvetica>> endobj"]
    for i, lines in enumerate(pages):
        content = "BT /F1 12 Tf 72 720 Td " + " ".join(f"({line}) Tj 0 -20 Td" for line in lines) + " ET"
        objects += [f"{10 + 2 * i} 0 obj <</Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    f"/Resources <</Font <</F1 3 0 R>>>> /Contents {11 + 2 * i} 0 R>> endobj",
                    f"{11 + 2 * i} 0 obj <</Length {len(content)}>> stream\n{content}\nendstream endobj"]
    return "\n".join(["%PDF-1.4", *objects, "trailer <</Root 1 0 R>>", "startxref", "0", "%%EOF"]).encode()


def test_marked_part_can_wrap_and_span_pdf_pages(db, resource_factory):
    pdf = make_pdf(["Open 9-5. [", "internal ]", "Margin 40%."], ["Supplier list."], ["Cost sheet. [/internal]", "Call us."])
    docs = load_resource(resource_factory(document_type="PDF", document=ContentFile(pdf, name="f.pdf")))
    assert [(d.metadata["page"], d.page_content.strip()) for d in docs] == [(1, "Open 9-5."), (3, "Call us.")]


def test_index_chat_never_reads_or_embeds_internal_documents(pg_vector_db, fake_rag_embeddings, mocker, chat, resource_factory):
    public = resource_factory(chat=chat, document_type="TXT", document=ContentFile(b"Open 9-5.", name="a.txt"))
    resource_factory(chat=chat, document_type="TXT", is_internal=True, document=ContentFile(b"Margin 40%.", name="b.txt"))
    load = mocker.patch("adey_apps.rag.ingest.load_resource", side_effect=load_resource)
    assert index_chat(chat) == 1
    assert [c.args[0] for c in load.call_args_list] == [public]


def test_index_chat_drops_chunks_of_a_document_marked_internal(pg_vector_db, fake_rag_embeddings, chat, resource_factory):
    resource = resource_factory(chat=chat, document_type="TXT", document=ContentFile(b"Margin 40%.", name="a.txt"))
    index_chat(chat)
    resource.is_internal = True
    resource.save()
    assert index_chat(chat) == 0
    assert rag_db.get_chunk_store().similarity_search("x", k=10, filter={"chat_id": str(chat.identifier)}) == []


@pytest.mark.parametrize("name, content, hint", [
    ("Team directory", "INTERNAL USE\nONLY\nAna, ext. 12", "INTERNAL USE ONLY"),
    ("Q3 meeting notes", "Raise prices in May.", "meeting notes"),
    ("q3_meeting_notes.txt", "Raise prices in May.", "meeting_notes"),
    ("Roadmap", "Kiosk app in June. Do not share with customers.", "Do not share"),
    ("Handbook", "Open 9-5. [internal]Confidential margin[/internal]", ""),
    ("FAQ", "Our internal medicine clinic is open 9-5.", ""),
])
def test_find_internal_hint(db, resource_factory, name, content, hint):
    resource = resource_factory(name=name, document_type="TXT", document=ContentFile(content.encode(), name="f.txt"))
    assert find_internal_hint(resource, load_resource(resource)) == hint


def test_index_chat_flags_existing_documents_that_look_internal(pg_vector_db, fake_rag_embeddings, chat, resource_factory):
    resource = resource_factory(chat=chat, document_type="TXT", document=ContentFile(b"Staff only: door code.", name="a.txt"))
    index_chat(chat)
    resource.refresh_from_db()
    assert resource.internal_hint == "Staff only"


@pytest.mark.parametrize("title", ["Staff directory", "Employee directory", "Payroll 2026", "Salaries",
                                   "Supplier costs", "Supplier prices", "Cost price"])
def test_sensitive_titles_warn(db, resource_factory, title):
    assert find_internal_hint(resource_factory(name=title), [])


def test_internal_link_keeps_public_text():
    text = "See [Internal](/x) doors. Open 9-5."
    assert strip_internal(text) == text


def test_nested_json_preserves_repeated_keys_and_marker_pairs(db, resource_factory):
    content = b'{"a":{"[internal]":"","x":"secret1","[/internal]":"","b":"public","[internal]":"","y":"secret2","[/internal]":""}}'
    resource = resource_factory(document_type="JSON", document=ContentFile(content, name="f.json"))
    [doc] = load_resource(resource)
    assert "secret" not in doc.page_content
    assert "public" in doc.page_content


def test_parentheses_in_plain_text_do_not_turn_a_marker_into_a_link(db, resource_factory):
    resource = resource_factory(document_type="TXT", document=ContentFile(b"[internal](secret)", name="f.txt"))
    docs = load_resource(resource)
    assert "secret" not in docs[0].page_content
    assert "unclosed" in find_internal_hint(resource, docs).lower()


@pytest.mark.parametrize("kind, text", [
    ("TXT", "[Internal medicine]"),
    ("MD", "[Internal Medicine][1]"),
    ("MD", "![Internal view](my pic.png)"),
    ("HTML", '<a href="/my page">Internal Medicine</a>'),
    ("HTML", '<script>var a=["internal",1]</script>'),
    ("JSON", '{"departments":["Internal medicine","Cardiology"],"h":"Public"}'),
    ("JSON", '{"departments":["internal"],"h":"Public"}'),
])
def test_ordinary_brackets_keep_public_content(db, resource_factory, kind, text):
    content = text if kind == "JSON" else text + " Public"
    resource = resource_factory(name="FAQ", document_type=kind, document=ContentFile(content.encode(), name="f"))
    docs = load_resource(resource)
    assert "Public" in docs[0].page_content
    assert not find_internal_hint(resource, docs)


def test_escaped_markers_leave_no_backslashes():
    assert strip_internal(r"Open \[internal\]secret\[/internal\] today") == "Open  today"


def test_inline_private_note_is_still_hidden():
    assert "secret" not in strip_internal("[internal: secret]")


@pytest.mark.parametrize("text", ["We run payroll", "Proof of salary", "See the staff directory",
                                  "Buy at cost price", "Compare supplier costs"])
def test_sensitive_title_words_do_not_warn_in_prose(db, resource_factory, text):
    resource = resource_factory(name="FAQ", document_type="TXT", document=ContentFile(text.encode(), name="f"))
    assert not find_internal_hint(resource, load_resource(resource))


@pytest.mark.parametrize("text", ["Open [internal section]secret[/internal section] today",
                                  "Open [internal - staff]secret[/internal - staff] today"])
def test_labelled_closing_markers_still_hide_what_came_before(text):
    assert strip_internal(text) == " today"


def test_amharic_passages_are_embedded_in_english_and_translated_once(
    pg_vector_db, fake_rag_embeddings, mocker, chat, resource_factory
):
    translate = mocker.patch("adey_apps.rag.ingest.to_english", side_effect=lambda texts: ["Delivery is free"] * len(texts))
    resource_factory(chat=chat, document_type="TXT", document=ContentFile("ማድረስ ነፃ ነው".encode(), name="a.txt"))
    resource_factory(chat=chat, document_type="TXT", document=ContentFile(b"Open 9-5", name="b.txt"))
    index_chat(chat)
    index_chat(chat)
    assert [len(call.args[0]) for call in translate.call_args_list] == [1]
    [nearest] = rag_db.get_chunk_store().similarity_search(
        "Delivery is free", k=1, filter={"chat_id": str(chat.identifier)}, hybrid_search_config=None
    )
    assert "ማድረስ ነፃ ነው" in nearest.page_content


def test_index_chat_keeps_old_index_when_translation_fails(pg_vector_db, fake_rag_embeddings, mocker, chat, resource_factory):
    resource_factory(chat=chat, document_type="TXT", document=ContentFile(b"keep me", name="a.txt"))
    index_chat(chat)
    resource_factory(chat=chat, document_type="TXT", document=ContentFile("ዋጋ".encode(), name="b.txt"))
    mocker.patch("adey_apps.rag.ingest.to_english", side_effect=RuntimeError("openai down"))
    with pytest.raises(RuntimeError):
        index_chat(chat)
    docs = rag_db.get_chunk_store().similarity_search("x", k=10, filter={"chat_id": str(chat.identifier)})
    assert len(docs) == 1
