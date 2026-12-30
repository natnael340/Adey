import uuid

import sqlalchemy
from django.db import migrations, models

from adey_apps.rag.db import CHUNK_TABLE, get_vector_engine


def link_chunks_to_versions(apps, schema_editor):
    resources = apps.get_model("rag", "Resource").objects
    for pk, slug, chat_id in resources.values_list("pk", "slug", "chat__identifier"):
        # AddField gave every existing row the same version
        version = uuid.uuid4()
        resources.filter(pk=pk).update(version=version)
        with get_vector_engine().begin() as connection:
            connection.execute(
                sqlalchemy.text(
                    f"""
                    UPDATE {CHUNK_TABLE}
                    SET langchain_metadata =
                        (langchain_metadata::jsonb || jsonb_build_object('version', CAST(:version AS text)))::json
                    WHERE chat_id = :chat_id AND langchain_metadata->>'resource' = :slug
                    """
                ),
                {"version": str(version), "chat_id": str(chat_id), "slug": slug},
            )


class Migration(migrations.Migration):

    dependencies = [
        ("rag", "0035_chat_widget_language_and_position"),
    ]

    operations = [
        migrations.AddField(
            model_name="resource",
            name="is_internal",
            field=models.BooleanField(default=False, verbose_name="Internal"),
        ),
        migrations.AddField(
            model_name="resource",
            name="internal_hint",
            field=models.CharField(blank=True, default="", editable=False, max_length=100),
        ),
        migrations.AddField(
            model_name="resource",
            name="version",
            field=models.UUIDField(default=uuid.uuid4, editable=False),
        ),
        migrations.RunPython(link_chunks_to_versions, reverse_code=migrations.RunPython.noop),
    ]
