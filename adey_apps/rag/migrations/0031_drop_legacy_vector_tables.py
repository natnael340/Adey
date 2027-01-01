from django.db import migrations


class Migration(migrations.Migration):
    # The previous backend still answers from these tables while a release rolls out.
    # Drop langchain_pg_embedding, langchain_pg_collection, checkpoints, checkpoint_blobs,
    # checkpoint_writes and checkpoint_migrations in the next release.

    dependencies = [
        ('rag', '0030_chatskill'),
    ]

    operations = []
