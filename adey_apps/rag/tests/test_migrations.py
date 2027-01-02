from importlib import import_module

import pytest
import sqlalchemy
from django.apps import apps
from django.core.files.base import ContentFile
from django.db import connection, migrations
from langchain_core.documents import Document

from adey_apps.rag import db as rag_db
from adey_apps.rag.constants import DOCUMENT_NEVER_BUILT
from adey_apps.rag.knowledge import claim
from adey_apps.rag.models import Chat, Resource
from adey_apps.rag.retrieval import hybrid_search, keyword_search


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

    import_module("adey_apps.rag.migrations.0038_resource_internal").link_chunks_to_versions(apps, None)

    assert {c.id for c in hybrid_search(chat_id, "passage")} == {r.slug for r in resources}
    Resource.objects.filter(pk=resources[0].pk).update(is_internal=True)
    assert [c.id for c in hybrid_search(chat_id, "passage")] == [resources[1].slug]


def test_previous_backend_can_still_add_documents(db, chat):
    with connection.cursor() as cursor:
        # tests run without migrations, so apply the database defaults to the model-built schema
        for name in ("0038_resource_internal", "0043_background_builds"):
            operations = import_module(f"adey_apps.rag.migrations.{name}").Migration.operations
            cursor.execute(next(o.sql for o in operations if isinstance(o, migrations.RunSQL)))
        cursor.execute(
            "INSERT INTO rag_resource (created, updated, chat_id, name, slug, document, document_type)"
            " VALUES (now(), now(), %s, 'FAQ', 'faq', 'faq.txt', 'TXT') RETURNING is_internal, internal_hint, version",
            [chat.pk],
        )
        is_internal, internal_hint, version = cursor.fetchone()
    assert (is_internal, internal_hint) == (False, "") and version
    assert claim().slug == "faq"


def test_document_the_previous_backend_left_without_an_address_gets_one(pg_vector_db, chat, resource_factory):
    resource = resource_factory(chat=chat, name="ዋጋ")
    Resource.objects.update(slug="")
    assert claim().slug
    resource.refresh_from_db()
    assert resource.slug


def test_release_gives_every_document_an_address(pg_vector_db, fake_rag_embeddings, chat, resource_factory):
    resource = resource_factory(chat=chat, name="ዋጋ", document_type="TXT", document=ContentFile(b"Open", name="f.txt"))
    Resource.objects.update(slug="")
    chat_id = str(chat.identifier)
    rag_db.get_chunk_store().add_documents([Document(page_content="Open", metadata={
        "chat_id": chat_id, "resource": "", "version": str(resource.version)})], ids=["old::0"])

    fill = import_module("adey_apps.rag.migrations.0043_background_builds").fill_empty_slugs
    fill(apps, None)
    # a migration that failed later: the passages are changed, the document is not
    Resource.objects.update(slug="")
    fill(apps, None)

    resource.refresh_from_db()
    assert resource.slug
    assert [c.id for c in hybrid_search(chat_id, "open")] == ["old::0"]
    rag_db.delete_document_chunks(chat_id, resource.slug)
    assert hybrid_search(chat_id, "open") == []


def test_release_publishes_only_documents_that_were_already_built(pg_vector_db, fake_rag_embeddings, chat, resource_factory):
    built, never = [resource_factory(chat=chat, document_type="TXT", document=ContentFile(b"Open", name="f.txt")) for _ in range(2)]
    # passages as the previous release stored them
    rag_db.get_chunk_store().add_documents([Document(page_content="Open", metadata={
        "chat_id": str(chat.identifier), "resource": built.slug, "version": str(built.version)})], ids=["old:0"])

    import_module("adey_apps.rag.migrations.0043_background_builds").mark_built_documents(apps, None)

    built.refresh_from_db(), never.refresh_from_db()
    assert (built.build_status, built.live_version, built.internal_accepted) == ("live", built.version, True)
    assert (never.build_status, never.build_error) == ("failed", DOCUMENT_NEVER_BUILT)
    assert claim() is None
    assert [c.id for c in hybrid_search(str(chat.identifier), "open")] == ["old:0"]


@pytest.mark.django_db
def test_previous_backend_can_insert_chats_and_messages(user):
    with connection.cursor() as cursor:
        # pytest uses --no-migrations, so apply the database defaults to its model-built schema.
        for name in (
            "rag.migrations.0034_message_unanswered", "rag.migrations.0035_chat_widget_language_and_position",
            "rag.migrations.0037_widget_delivery", "users.migrations.0024_workspaces",
            "rag.migrations.0040_chat_workspace", "rag.migrations.0040_reply_languages",
        ):
            migration = import_module(f"adey_apps.{name}").Migration
            for operation in migration.operations:
                if isinstance(operation, migrations.RunSQL):
                    cursor.execute(operation.sql)

        cursor.execute("""
            INSERT INTO rag_chat (created, updated, identifier, name, slug, business_name, business_description,
                                  assistant_name, assistant_role, allowed_urls, intro_text, user_id, status)
            VALUES (now(), now(), gen_random_uuid(), 'Shop', 'shop', 'Shop', '', 'Sam', '', '{}', 'Hi', %s, 'ready')
            RETURNING id, widget_language, widget_position, reply_languages, greetings::text
        """, [user.pk])
        chat_id, *defaults = cursor.fetchone()
        assert defaults == ["en", "right", [], "{}"]
        assert Chat.objects.get(pk=chat_id).workspace == user.workspaces.get()
        cursor.execute("""
            INSERT INTO rag_message (created, updated, chat_id, session_id, username, message, message_type, seen)
            VALUES (now(), now(), %s, 'visitor', 'Anonymous', 'Hello', 'HUMAN', true)
            RETURNING unanswered, delivery, sources::text, language
        """, [chat_id])
        assert cursor.fetchone() == (False, "", "[]", "")


def test_existing_bots_move_over(db, user_factory):
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE rag_chat ALTER COLUMN workspace_id DROP NOT NULL")
    chats = [Chat.objects.create(name="Support", user=user_factory()) for _ in range(2)]

    import_module("adey_apps.rag.migrations.0040_chat_workspace").attach_chats(apps, None)

    for chat in chats:
        chat.refresh_from_db()
        assert chat.workspace == chat.user.workspaces.get()


def test_passages_from_before_and_during_a_deploy_get_their_search_words(pg_vector_db, fake_rag_embeddings):
    def execute(sql):
        with rag_db.get_vector_engine().begin() as connection:
            connection.execute(sqlalchemy.text(sql))

    def add(*ids):  # names no search_words column, like the previous backend
        rag_db.get_chunk_store().add_documents(
            [Document(page_content="Żółty ręcznik", metadata={"chat_id": "a", "version": "v1"}) for _ in ids], ids=list(ids)
        )

    def found():
        return {c.id for c in keyword_search("a", "zolte reczniki", k=20, versions=["v1"])}

    execute("DROP TRIGGER rag_chunks_search_words ON rag_chunks; ALTER TABLE rag_chunks DROP COLUMN search_words")
    add("before1", "before2", "before3")
    rag_db.create_chunk_table(rag_db.get_pg_engine())
    add("during")
    assert found() == {"during"}
    rag_db.fill_search_words(batch=2)
    assert found() == {"before1", "before2", "before3", "during"}
