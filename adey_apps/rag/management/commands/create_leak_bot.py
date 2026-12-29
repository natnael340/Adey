from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from adey_apps.rag.evaluation import EVALS_DIR, create_leak_bot


class Command(BaseCommand):
    help = "Create (or reset) and build the invented bot used by the leak cases, owned by the given user"

    def add_arguments(self, parser):
        parser.add_argument("email", type=str)

    def handle(self, email, **options):
        user = get_user_model().objects.filter(email=email).first()
        if user is None:
            raise CommandError("No user exists with the given email.")
        chat = create_leak_bot(user)
        self.stdout.write(f"Now run: python manage.py eval_rag {chat.pk} {EVALS_DIR / 'leaks.jsonl'}")
