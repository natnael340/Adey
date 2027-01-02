import uuid

import sqlalchemy
from django.db import migrations, models

from adey_apps.rag.constants import DOCUMENT_NEVER_BUILT
from adey_apps.rag.db import CHUNK_TABLE, get_vector_engine

DEFAULTS = {
    "internal_accepted": "false", "build_status": "'waiting'", "build_progress": "0", "build_error": "''", "build_attempts": "0",
}


def mark_built_documents(apps, schema_editor):
    resources = apps.get_model("rag", "Resource").objects.filter(is_internal=False)
    with get_vector_engine().connect() as connection:
        built = set(connection.execute(
            sqlalchemy.text(f"SELECT DISTINCT langchain_metadata->>'version' FROM {CHUNK_TABLE}")
        ).scalars())
    for pk, version in resources.values_list("pk", "version"):
        if str(version) in built:
            resources.filter(pk=pk).update(live_version=version, build_status="live", internal_accepted=True)
        else:
            # its owner never chose Build, so it must not go live by itself now
            resources.filter(pk=pk).update(build_status="failed", build_error=DOCUMENT_NEVER_BUILT)


def fill_empty_slugs(apps, schema_editor):
    """An Amharic or Arabic name used to give an empty slug, and no request can reach a document without one."""
    resources = apps.get_model("rag", "Resource").objects.filter(slug="")
    for pk, chat_id, version in resources.values_list("pk", "chat__identifier", "version"):
        slug = uuid.uuid4().hex[:8]
        resources.filter(pk=pk).update(slug=slug)
        with get_vector_engine().begin() as connection:
            connection.execute(sqlalchemy.text(f"""
                UPDATE {CHUNK_TABLE}
                SET langchain_metadata = (langchain_metadata::jsonb || jsonb_build_object('resource', CAST(:slug AS text)))::json
                WHERE chat_id = :chat_id AND langchain_metadata->>'version' = :version
            """), {"slug": slug, "chat_id": str(chat_id), "version": str(version)})


class Migration(migrations.Migration):

    dependencies = [
        ("rag", "0042_chunk_search_words"),
    ]

    operations = [
        migrations.AddField("resource", "internal_accepted", models.BooleanField(default=False, editable=False)),
        migrations.AddField("resource", "live_version", models.UUIDField(editable=False, null=True)),
        migrations.AddField("resource", "build_status", models.CharField(
            choices=[("waiting", "Waiting"), ("building", "Building"), ("review", "Looks internal, waits for the owner"),
                     ("live", "Live"), ("failed", "Failed")],
            default="waiting", editable=False, max_length=8,
        )),
        migrations.AddField("resource", "build_progress", models.PositiveSmallIntegerField(default=0, editable=False)),
        migrations.AddField("resource", "build_error", models.CharField(blank=True, default="", editable=False, max_length=200)),
        migrations.AddField("resource", "build_attempts", models.PositiveSmallIntegerField(default=0, editable=False)),
        migrations.AddField("resource", "build_seen", models.DateTimeField(editable=False, null=True)),
        # the old backend keeps adding documents while a release rolls out, without naming these columns
        migrations.RunSQL(
            "ALTER TABLE rag_resource " + ", ".join(f"ALTER COLUMN {c} SET DEFAULT {v}" for c, v in DEFAULTS.items()),
            reverse_sql="ALTER TABLE rag_resource " + ", ".join(f"ALTER COLUMN {c} DROP DEFAULT" for c in DEFAULTS),
        ),
        migrations.RunPython(mark_built_documents, reverse_code=migrations.RunPython.noop),
        migrations.RunPython(fill_empty_slugs, reverse_code=migrations.RunPython.noop),
    ]
