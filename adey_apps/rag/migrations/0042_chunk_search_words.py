from django.db import migrations

from adey_apps.rag.db import create_chunk_table, fill_search_words, get_pg_engine


def add_search_words(apps, schema_editor):
    create_chunk_table(get_pg_engine())
    fill_search_words()


class Migration(migrations.Migration):

    dependencies = [
        ("rag", "0041_merge_workspace_and_languages"),
    ]

    operations = [
        migrations.RunPython(add_search_words, reverse_code=migrations.RunPython.noop),
    ]
