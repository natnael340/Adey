from importlib import import_module

import pytest
from django.db import connection, migrations


@pytest.mark.django_db
def test_previous_backend_can_insert_chats_and_messages(user):
    with connection.cursor() as cursor:
        # pytest uses --no-migrations, so apply the database defaults to its model-built schema.
        for name in ("0034_message_unanswered", "0035_chat_widget_language_and_position", "0036_widget_delivery"):
            migration = import_module(f"adey_apps.rag.migrations.{name}").Migration
            for operation in migration.operations:
                if isinstance(operation, migrations.RunSQL):
                    cursor.execute(operation.sql)

        cursor.execute("""
            INSERT INTO rag_chat (created, updated, identifier, name, slug, business_name, business_description,
                                  assistant_name, assistant_role, allowed_urls, intro_text, user_id, status)
            VALUES (now(), now(), gen_random_uuid(), 'Shop', 'shop', 'Shop', '', 'Sam', '', '{}', 'Hi', %s, 'ready')
            RETURNING id, widget_language, widget_position
        """, [user.pk])
        chat_id, language, position = cursor.fetchone()
        assert (language, position) == ("en", "right")
        cursor.execute("""
            INSERT INTO rag_message (created, updated, chat_id, session_id, username, message, message_type, seen)
            VALUES (now(), now(), %s, 'visitor', 'Anonymous', 'Hello', 'HUMAN', true)
            RETURNING unanswered, delivery, sources::text
        """, [chat_id])
        assert cursor.fetchone() == (False, "", "[]")
