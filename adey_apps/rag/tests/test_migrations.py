from importlib import import_module

from django.apps import apps
from django.core.files.base import ContentFile
from langchain_core.documents import Document

from adey_apps.rag import db as rag_db
from adey_apps.rag.models import Resource
from adey_apps.rag.retrieval import hybrid_search


def test_existing_passages_stay_searchable_and_can_then_be_hidden(
    pg_vector_db, fake_rag_embeddings, chat, resource_factory
):
    chat_id = str(chat.identifier)
    resources = [resource_factory(chat=chat, document=ContentFile(b"x", name="f.txt")) for _ in range(2)]
    # AddField gives every existing row the same default
    Resource.objects.update(version=resources[0].version)
    rag_db.get_chunk_store().add_documents(
        [Document(page_content=f"Passage of {r.slug}", metadata={"chat_id": chat_id, "resource": r.slug}) for r in resources],
        ids=[r.slug for r in resources],
    )

    import_module("adey_apps.rag.migrations.0035_resource_internal").link_chunks_to_versions(apps, None)

    assert {c.id for c in hybrid_search(chat_id, "passage")} == {r.slug for r in resources}
    Resource.objects.filter(pk=resources[0].pk).update(is_internal=True)
    assert [c.id for c in hybrid_search(chat_id, "passage")] == [resources[1].slug]
