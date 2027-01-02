import csv
import html
import io
import json
import re
import unicodedata
from collections import defaultdict

from langchain_core.documents import Document
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter
from markdownify import markdownify
from pypdf import PdfReader

from adey_apps.rag.db import add_chunks, delete_chat_chunks, delete_stale_chat_chunks, stored_english
from adey_apps.rag.models import Chat, Resource
from adey_apps.rag.translation import needs_english, to_english
from adey_apps.rag.utils import clean_text

CHUNK_SIZE = 1000
CHUNK_OVERLAP = 150

_SEPARATOR_LINE = re.compile(r"^\|[\s:|-]*-[\s:|-]*$")
_BRACKETS = re.compile(r"[\[［【](?P<label>[^\[\]［］【】]*)[\]］】]")
_BRACKET_ENTITY = re.compile(r"&(?:#0*9[13]|#x0*5[bd]|[lr](?:brack|sqb));", re.IGNORECASE)
_MARKER_LINE_END = re.compile(r"[ \t]*\r?\n")
_LINK_TARGET = re.compile(r'\((?:[^()\s]|\([^()\s]*\))+(?:\s+"[^"\n]*")?\)')
_MARKER_LABELS = {"internal", "internalnote", "internalnotes", "internalonly", "internaluse", "internaluseonly"}
_INTERNAL_TITLE = re.compile(
    r"(?<![^\W_])(?:(?:staff|employees?) director(?:y|ies)|payroll|salar(?:y|ies)"
    r"|supplier (?:costs?|prices?|pricing)|cost prices?)(?![^\W_])".replace(" ", r"[\s_-]+"),
    re.IGNORECASE,
)
_LOOKS_INTERNAL = re.compile(
    r"(?<![^\W_])(?:(?:strictly |company )?confidential|(?:internal|staff|employees?)(?: use)? only|internal use"
    r"|internal (?:notes?|memo|documents?|contacts?|directory|pric(?:es?|ing))|meeting (?:notes|minutes)"
    r"|(?:do not|don't|not to be|must not be) (?:be )?(?:shared?|distributed?|announced?|disclosed?|forward(?:ed)?)"
    r"|not for (?:customers|the public|public release|distribution)|unannounced|under embargo)(?![^\W_])".replace(" ", r"[\s_-]+"),
    re.IGNORECASE,
)
_MD_HEADERS = [("#", "h1"), ("##", "h2"), ("###", "h3")]


def strip_internal(text: str, metadata: dict | None = None) -> str:
    """Remove marked passages, preserving PDF page breaks even inside markers."""
    kind = metadata.get("type") if metadata else "MD"
    text = _BRACKET_ENTITY.sub(lambda m: html.unescape(m[0]), text)
    public, depth, start = [], 0, 0
    for match in _BRACKETS.finditer(text):
        # Normalize only the label. HTML closing tags must never count as a closing slash.
        label = unicodedata.normalize("NFKC", html.unescape(match["label"])).casefold()
        if kind == "JSON":
            # Pretty-printed arrays span lines. Literal newlines inside JSON strings are escaped.
            if "\n" in match["label"]:
                continue
            # Consume escaped backslashes in pairs before interpreting whitespace escapes.
            label = re.sub(r"\\[\\nrtfb]", "", label)
        label = re.sub(r"<[^<>]*>", "", label)
        label = label.partition(":")[0]
        label = re.sub(r"[^a-z0-9/]", "", label.replace("⁄", "/").replace("∕", "/"))
        closing = label.startswith("/")
        if label.lstrip("/") not in _MARKER_LABELS and not label.startswith("/internal"):
            continue
        if kind in ("MD", "HTML") and not closing and not depth and _LINK_TARGET.match(text, match.end()):
            continue

        before = text[start:match.start()]
        if before.endswith("\\"):
            before = before[:-1]
        start = match.end()
        if depth or closing:
            public.append("\f" * before.count("\f"))
        else:
            public.append(before)
        public.append("\f" * match[0].count("\f"))
        if closing:
            depth = max(0, depth - 1)
        else:
            depth += 1
        newline = _MARKER_LINE_END.match(text, start)
        if newline and not before.rpartition("\n")[2].strip(" \t"):
            start = newline.end()

    if depth and metadata is not None:
        metadata["unclosed_internal"] = True
    public.append("\f" * text[start:].count("\f") if depth else text[start:])
    return "".join(public)


class _JsonObject(dict):
    """Let json.dumps pretty-print every pair, including repeated marker keys."""

    def __init__(self, pairs):
        super().__init__(pairs)
        self.pairs = pairs

    def items(self):
        return self.pairs


def find_internal_hint(resource: Resource, docs: list[Document]) -> str:
    """The first phrase suggesting customers should not see this document, or an empty string."""
    if any(d.metadata.get("unclosed_internal") for d in docs):
        return "Unclosed [internal] marker"
    match = _INTERNAL_TITLE.search(resource.name) or _LOOKS_INTERNAL.search(resource.name)
    if not match:
        match = _LOOKS_INTERNAL.search("\n".join(d.page_content for d in docs))
    return " ".join(match[0].split())[:100] if match else ""


def load_resource(resource: Resource) -> list[Document]:
    metadata = {
        "chat_id": str(resource.chat.identifier),
        "title": resource.name,
        "resource": resource.slug,
        "version": str(resource.version),
        "type": resource.document_type,
    }
    with resource.document.open("rb") as file:
        data = file.read()
    if resource.document_type == Resource.DocumentTypeChoices.PDF:
        # shortcut: PDF tables are chunked as prose, use a layout-aware PDF parser if customers upload table-heavy PDFs
        pages = ((page.extract_text() or "").replace("\f", "\n") for page in PdfReader(io.BytesIO(data)).pages)
        return [
            Document(page_content=text, metadata={**metadata, "page": number})
            for number, text in enumerate(strip_internal("\f".join(pages), metadata).split("\f"), start=1)
            if text.strip() or metadata.get("unclosed_internal")
        ]
    text = data.decode("utf-8", errors="replace")
    if resource.document_type == Resource.DocumentTypeChoices.JSON:
        parsed = json.loads(text, object_pairs_hook=_JsonObject)
        text = strip_internal(json.dumps(parsed, indent=2, ensure_ascii=False), metadata)
    elif resource.document_type == Resource.DocumentTypeChoices.HTML:
        # twice: comments vanish in markdownify, and markers split across tags only join up after it
        markdown = markdownify(strip_internal(text, metadata), heading_style="ATX")
        text = clean_text(strip_internal(markdown, metadata))
    else:
        text = clean_text(strip_internal(text, metadata))
    return [Document(page_content=text, metadata={**metadata, "page": None})]


def split_table(header: str, rows: list[str], chunk_size: int = CHUNK_SIZE) -> list[str]:
    chunks, current = [], []
    for row in rows:
        if current and len("\n".join([header, *current, row])) > chunk_size:
            chunks.append("\n".join([header, *current]))
            current = []
        current.append(row)
    if current:
        chunks.append("\n".join([header, *current]))
    return chunks


def _starts_table(lines: list[str], i: int) -> bool:
    return lines[i].startswith("|") and i + 1 < len(lines) and bool(_SEPARATOR_LINE.match(lines[i + 1]))


def _split_markdown_tables(text: str) -> list[str | tuple[str, list[str]]]:
    lines = text.split("\n")
    parts, prose, i = [], [], 0
    while i < len(lines):
        if _starts_table(lines, i):
            if prose:
                parts.append("\n".join(prose))
                prose = []
            header, i, rows = "\n".join(lines[i:i + 2]), i + 2, []
            while i < len(lines) and lines[i].startswith("|") and not _starts_table(lines, i):
                rows.append(lines[i])
                i += 1
            parts.append((header, rows))
        else:
            prose.append(lines[i])
            i += 1
    if prose:
        parts.append("\n".join(prose))
    return parts


def _csv_table(text: str) -> tuple[str, list[str]]:
    records = []
    for record in csv.reader(io.StringIO(text, newline="")):
        if not record:
            continue
        out = io.StringIO()
        csv.writer(out, lineterminator="").writerow(record)
        records.append(out.getvalue())
    return (records[0], records[1:]) if records else ("", [])


def split_documents(docs: list[Document]) -> list[Document]:
    prose_splitter = RecursiveCharacterTextSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)
    markdown_splitter = MarkdownHeaderTextSplitter(_MD_HEADERS)
    counters = defaultdict(int)
    chunks = []

    for doc in docs:
        meta = doc.metadata
        sections: list[tuple[list[str], str]]
        if meta["type"] in (Resource.DocumentTypeChoices.MD, Resource.DocumentTypeChoices.HTML):
            sections = [
                (
                    [s.metadata[key] for _, key in _MD_HEADERS if key in s.metadata],
                    clean_text(s.page_content),
                )
                for s in markdown_splitter.split_text(doc.page_content)
            ]
        else:
            sections = [([], doc.page_content)]

        for path, text in sections:
            title = " › ".join([meta["title"], *path])
            if meta["type"] == Resource.DocumentTypeChoices.CSV:
                header, rows = _csv_table(text)
                bodies = split_table(header, rows) if header else []
            else:
                bodies = []
                for part in _split_markdown_tables(text):
                    if isinstance(part, str):
                        bodies += [b for b in prose_splitter.split_text(part) if b.strip()]
                    else:
                        bodies += split_table(*part)
            for body in bodies:
                key = (meta["chat_id"], meta["resource"])
                chunk_id = f"{meta['chat_id']}:{meta['resource']}:{counters[key]}"
                counters[key] += 1
                chunks.append(Document(
                    page_content=f"{title}\n\n{body}",
                    metadata={**meta, "chunk_id": chunk_id},
                ))
    return chunks


def add_english(chat_id: str, chunks: list[Document]) -> None:
    """Translate the passages the embedding model can't read, reusing translations of unchanged ones."""
    # shortcut: a build runs inside the web request (300 s at most), so very large Amharic bots need it moved to the background
    foreign = [c for c in chunks if needs_english(c.page_content)]
    if not foreign:
        return
    known = stored_english(chat_id)
    new = list(dict.fromkeys(c.page_content for c in foreign if c.page_content not in known))
    known |= zip(new, to_english(new))
    for chunk in foreign:
        chunk.metadata["english"] = known[chunk.page_content]


def index_chat(chat: Chat) -> int:
    docs = []
    for resource in chat.resource_set.filter(is_internal=False):
        loaded = load_resource(resource)
        Resource.objects.filter(pk=resource.pk, version=resource.version).update(
            internal_hint=find_internal_hint(resource, loaded)
        )
        docs.extend(loaded)
    chunks = split_documents(docs)
    chat_id = str(chat.identifier)
    if not chunks:
        delete_chat_chunks(chat_id)
        return 0
    ids = [c.metadata["chunk_id"] for c in chunks]
    add_english(chat_id, chunks)
    add_chunks(chunks, ids)
    delete_stale_chat_chunks(chat_id, ids)
    return len(chunks)
