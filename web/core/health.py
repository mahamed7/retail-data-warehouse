"""Is the service working? Looked at every few minutes by manage.py watch_service, which writes to the owner.

The messages go by email, so they hold no names, numbers or file contents of any shop.
"""

import shutil
import time
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import DatabaseError, close_old_connections, connection
from django.utils import timezone

QUEUE_STUCK_AFTER = timedelta(minutes=30)
BACKUP_OLD_AFTER = timedelta(hours=26)  # one a day, with room for a slow one
FIRST_BACKUP_WITHIN = timedelta(hours=2)
LEAST_FREE_DISK = 0.15


def status_file(name: str) -> Path:
    return settings.STATUS_DIR / name


def beat() -> None:
    """The import worker says it is alive."""
    path = status_file("worker")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()


def age(name: str) -> timedelta | None:
    try:
        return timedelta(seconds=max(0, time.time() - status_file(name).stat().st_mtime))
    except FileNotFoundError:
        return None


def problems() -> dict[str, str]:
    """What is wrong now: a short key, and a sentence for the owner."""
    found = {}
    try:
        close_old_connections()
        with connection.cursor() as cursor:
            cursor.execute("select 1")
        found |= import_problems()
        if age("backup") is None and in_use():
            found["backup"] = "There has been no backup yet."
    except DatabaseError:
        found["database"] = "The accounts database does not answer, so nobody can use the site."
    backup = age("backup")
    if backup is not None and backup > BACKUP_OLD_AFTER:
        found["backup"] = f"The last good backup is {backup.total_seconds() / 3600:.0f} hours old."
    disk = shutil.disk_usage(settings.WEB_DATA)
    if disk.free < LEAST_FREE_DISK * disk.total:
        found["disk"] = f"The disk is nearly full: {disk.free / 1024**3:.1f} GB left."
    return found


def in_use() -> bool:
    """Someone signed up long enough ago for a first backup. An empty server has nothing to back up."""
    from accounts.models import User

    return User.objects.filter(date_joined__lt=timezone.now() - FIRST_BACKUP_WITHIN).exists()


def import_problems() -> dict[str, str]:
    from uploads import reasons
    from uploads.imports import ABANDONED_AFTER
    from uploads.models import Upload

    found, now, Status = {}, timezone.now(), Upload.Status
    # The worker is silent while it imports one file. A killed one is therefore noticed only when that file's time is up.
    busy = Upload.objects.filter(status=Status.RUNNING, started_at__gt=now - ABANDONED_AFTER).exists()
    silent = age("worker")
    if not busy and (silent is None or silent > timedelta(seconds=settings.WORKER_SILENT_SECONDS)):
        found["worker"] = "The import worker has stopped, so uploaded files are waiting and dashboards are not updated."
    if Upload.objects.filter(status=Status.QUEUED, created_at__lt=now - QUEUE_STUCK_AFTER).exists():
        found["queue"] = "A file has been waiting for more than 30 minutes."
    failed = Upload.objects.filter(status=Status.FAILED, reason__in=(reasons.OURS, reasons.TOO_SLOW),
                                   finished_at__gt=now - timedelta(hours=1)).count()
    if failed:
        found["imports"] = f"{failed} import(s) failed in the past hour for a reason that is not in the shop's file."
    return found
