from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from adey_apps.rag.evaluation import EVAL_BOTS, EVALS_DIR, create_eval_bot


class Command(BaseCommand):
    help = "Create (or reset) the bots used by the eval cases, owned by the given user"

    def add_arguments(self, parser):
        parser.add_argument("email", type=str)

    def handle(self, email, **options):
        user = get_user_model().objects.filter(email=email).first()
        if user is None:
            raise CommandError("No user exists with the given email.")
        for bot in EVAL_BOTS:
            chat = create_eval_bot(bot, user)
            self.stdout.write(f"python manage.py eval_rag {chat.pk} {EVALS_DIR / bot}.jsonl")
