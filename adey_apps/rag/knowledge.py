"""Builds documents in the background. The Resource row is the queue, so nothing is lost with the broker or a worker."""
import logging
import threading
from contextlib import contextmanager
from datetime import timedelta

from celery.exceptions import SoftTimeLimitExceeded
from django.db import connection, transaction
from django.db.models import Q, QuerySet
from django.utils.timezone import now

from adey_apps.rag.constants import DOCUMENT_BUILD_FAILED, DOCUMENT_RETRY, DOCUMENT_UNFINISHED
from adey_apps.rag.db import delete_document_chunks
from adey_apps.rag.ingest import NeedsReview, Superseded, UnusableDocument, index_document
from adey_apps.rag.models import Resource

logger = logging.getLogger(__name__)

Status = Resource.BuildStatusChoices
MAX_ATTEMPTS = 3
HEARTBEAT = 20  # seconds
RETRY_AFTER = timedelta(seconds=90)  # also how long a build may stay silent before another worker takes it over


def claim() -> Resource | None:
    """The oldest document that waits for a build, or whose build died."""
    late = Q(build_seen__isnull=True) | Q(build_seen__lt=now() - RETRY_AFTER)
    waiting = Resource.objects.filter(late, is_internal=False, build_status__in=[Status.WAITING, Status.BUILDING])
    # died without an error: out of memory, or cut off by a deploy
    waiting.filter(build_attempts__gte=MAX_ATTEMPTS).update(build_status=Status.FAILED, build_error=DOCUMENT_UNFINISHED)
    with transaction.atomic():
        resource = waiting.select_related("chat").select_for_update(skip_locked=True, of=("self",)).order_by("pk").first()
        if resource:
            resource.build_status = Status.BUILDING
            resource.build_attempts += 1
            resource.build_seen = now()
            resource.build_error = ""
            # the slug too: save() fills in an empty one, which the previous backend may have left
            resource.save(update_fields=["slug", "build_status", "build_attempts", "build_error", "build_seen"])
    return resource


@contextmanager
def _heartbeat(mine: QuerySet):
    done = threading.Event()

    def beat():
        while not done.wait(HEARTBEAT):
            try:
                mine.update(build_seen=now())
            except Exception:
                logger.exception("could not save the heartbeat of a build")
            finally:
                connection.close()

    thread = threading.Thread(target=beat, daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join()


def build_next() -> bool:
    """Build one waiting document. False when none is waiting."""
    resource = claim()
    if resource is None:
        return False
    mine = Resource.objects.filter(
        pk=resource.pk, version=resource.version, build_attempts=resource.build_attempts, is_internal=False
    )

    def report(percent: int) -> None:
        if not mine.update(build_progress=percent, build_seen=now()):
            raise Superseded

    try:
        with _heartbeat(mine):
            index_document(resource, report)
    except (NeedsReview, Superseded):
        pass
    except UnusableDocument as error:
        mine.update(build_status=Status.FAILED, build_error=str(error))
    except Exception as error:
        logger.exception("could not build resource=%s", resource.pk)
        if resource.build_attempts >= MAX_ATTEMPTS:
            message = DOCUMENT_UNFINISHED if isinstance(error, SoftTimeLimitExceeded) else DOCUMENT_BUILD_FAILED
            mine.update(build_status=Status.FAILED, build_error=message)
        else:
            # soon after the first failure, half an hour after the second, to outlast an outage
            seen = now() + timedelta(minutes=30) * (resource.build_attempts - 1)
            mine.update(build_status=Status.WAITING, build_error=DOCUMENT_RETRY, build_seen=seen)
    # by pk too: its slug may have changed, and its live passages still carry the old one
    same = Q(pk=resource.pk) | Q(slug=resource.slug)
    if not Resource.objects.filter(same, chat=resource.chat_id, is_internal=False).exists():
        delete_document_chunks(str(resource.chat.identifier), resource.slug)
    return True


def wake_builder() -> None:
    from adey_apps.rag.tasks import build_documents

    try:
        with build_documents.app.connection_for_write() as broker:
            # the owner waits for this upload; by default a missing broker takes 6 seconds, even with retry=False
            broker.connect_timeout = 2
            broker.transport_options = {"max_retries": 1, "interval_start": 0, "interval_step": 0}
            build_documents.apply_async(connection=broker, retry=False)
    except Exception:
        # the document is saved as waiting, and the worker looks for those every minute
        logger.exception("could not wake the document builder")
