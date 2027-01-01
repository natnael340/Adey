from django.db import migrations

CONSTRAINT = "rag_chat_tools_chat_id_d1248e3f_fk_rag_chat_id"


class Migration(migrations.Migration):

    dependencies = [
        ("rag", "0038_resource_internal"),
    ]

    # The previous backend still reads rag_agenttool and rag_chat_tools while a release rolls out, so only the models
    # go now. Without the foreign key, bots that still have a row in rag_chat_tools can be deleted.
    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RemoveField(model_name="chat", name="tools"),
                migrations.DeleteModel(name="AgentTool"),
            ],
            database_operations=[
                migrations.RunSQL(
                    f"ALTER TABLE rag_chat_tools DROP CONSTRAINT {CONSTRAINT}",
                    reverse_sql=[
                        "DELETE FROM rag_chat_tools WHERE chat_id NOT IN (SELECT id FROM rag_chat)",
                        f"ALTER TABLE rag_chat_tools ADD CONSTRAINT {CONSTRAINT} FOREIGN KEY (chat_id)"
                        " REFERENCES rag_chat (id) DEFERRABLE INITIALLY DEFERRED",
                    ],
                ),
            ],
        ),
    ]
