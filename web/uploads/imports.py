"""The import queue: adding a file to it, and the worker's side (see management/commands/run_imports.py).

An upload is QUEUED, then RUNNING while one worker has it, then DONE, NEEDS_FIXING or FAILED. The work
itself is pipeline/run_shop.py in a process of its own; its exit code and files tell us how it went.
"""

import csv
import json
import logging
import os
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files import File
from django.db import IntegrityError, close_old_connections, transaction
from django.db.models import F
from django.utils import timezone

from shops.models import Shop

from . import reasons
from .guard import STOPPED
from .models import Upload

log = logging.getLogger("uploads")

MAX_WAITING = 3  # per shop. Each file replaces the one before, so a longer queue is only wasted work
MAX_WAITING_PER_PERSON = 5  # in all their shops together, or many shops would fill everyone's queue
KEEP_FILES = 3  # per shop, plus the file the dashboard was made from
TIME_LIMIT = 15 * 60  # seconds; an import normally takes about one minute
# guard.py stops an import at its time limit, or at once when its worker dies. After this it is surely gone.
ABANDONED_AFTER = timedelta(seconds=TIME_LIMIT + 5 * 60)
MAX_ATTEMPTS = 2  # a file that takes the worker down with it is not tried for ever
PROBLEMS_SHOWN = 200  # the download has them all
# All the import gets of our environment, so that it never holds our secrets, now or later: what Python, dbt and
# PostgreSQL's client need on Linux and Windows. LD_LIBRARY_PATH is for a Python outside the usual places (CI).
PASSED_ON = {
    "PATH", "LD_LIBRARY_PATH", "PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "DUKAAN_DBT",
    "HOME", "USER", "LOGNAME", "TMPDIR", "TZ", "LANG", "LANGUAGE", "SSL_CERT_FILE", "SSL_CERT_DIR",
    "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "USERPROFILE", "USERNAME",
    "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
}
PASSED_ON_PREFIXES = ("PG", "LC_")

Status = Upload.Status


class CannotQueue(Exception):
    """The shop or the person has enough waiting, or this file can no longer be continued."""

    def __init__(self, waiting: int = 0):
        self.waiting = waiting


# --------------------------------------------------------------------------- #
# Adding to the queue
# --------------------------------------------------------------------------- #
def enqueue(shop: Shop, user, file, name: str, options: dict) -> Upload:
    with transaction.atomic():
        # Two requests at once must not both fit in the last place. Always the shop first, so they cannot deadlock.
        Shop.objects.select_for_update().get(pk=shop.pk)
        get_user_model().objects.select_for_update(no_key=True).get(pk=user.pk)
        active = Upload.objects.filter(status__in=Upload.ACTIVE)
        for theirs, most in ((active.filter(shop=shop), MAX_WAITING),
                             (active.filter(uploaded_by=user), MAX_WAITING_PER_PERSON)):
            if (waiting := theirs.count()) >= most:
                raise CannotQueue(waiting)
        return Upload.objects.create(shop=shop, uploaded_by=user, file=file, original_name=name, options=options)


def leave_rows_out(upload: Upload, user) -> Upload:
    """A new attempt with the same file, so what happened to this one stays on record."""
    with transaction.atomic():
        Shop.objects.select_for_update().get(pk=upload.shop_id)
        if not upload.can_leave_rows_out or not upload.file.storage.exists(upload.file.name):
            raise CannotQueue
        with upload.file.open("rb") as handle:
            return enqueue(upload.shop, user, File(handle, name=upload.file.name), upload.original_name,
                           {**upload.options, "skip_bad_rows": True})


# --------------------------------------------------------------------------- #
# Taking from the queue
# --------------------------------------------------------------------------- #
def recover_abandoned() -> None:
    """Put back what a killed worker left RUNNING."""
    for upload in Upload.objects.filter(status=Status.RUNNING, started_at__lt=timezone.now() - ABANDONED_AFTER):
        log.warning("upload %s was abandoned by its worker (attempt %s)", upload.pk, upload.attempts)
        if upload.attempts < MAX_ATTEMPTS:
            release(upload, status=Status.QUEUED, started_at=None)
        else:
            release(upload, status=Status.FAILED, reason=reasons.OURS, finished_at=timezone.now())


def claim() -> Upload | None:
    """The next waiting upload of a shop with nothing running, now ours.

    A shop's files go in order, because the last one stays on the dashboard. Between shops, whoever had the
    fewest imports in the past hour goes first, then whoever waited longest.
    """
    busy = Upload.objects.filter(status=Status.RUNNING).values("shop")
    waiting = Upload.objects.filter(status=Status.QUEUED).exclude(shop__in=busy).order_by("created_at")
    first_of_shop: dict = {}
    for pk, shop, person in waiting.values_list("pk", "shop", "uploaded_by"):
        first_of_shop.setdefault(shop, (pk, person))
    recent = Counter(Upload.objects.filter(started_at__gte=timezone.now() - timedelta(hours=1))
                     .values_list("uploaded_by", flat=True))
    for pk, _person in sorted(first_of_shop.values(), key=lambda item: recent[item[1]]):  # keeps the order of equals
        try:
            with transaction.atomic():
                ours = Upload.objects.filter(pk=pk, status=Status.QUEUED).update(
                    status=Status.RUNNING, started_at=timezone.now(), attempts=F("attempts") + 1)
        except IntegrityError:  # another worker has just started a file of this shop
            continue
        if ours:
            return Upload.objects.select_related("shop").get(pk=pk)
    return None


def release(upload: Upload, **changes) -> bool:
    """Change an upload only if it is still the claim we know: it may have been taken over or deleted."""
    return bool(Upload.objects.filter(pk=upload.pk, status=Status.RUNNING, started_at=upload.started_at).update(**changes))


# --------------------------------------------------------------------------- #
# Doing the work
# --------------------------------------------------------------------------- #
@dataclass
class Outcome:
    status: str
    reason: str = ""
    detail: str = ""
    report: dict = field(default_factory=dict)
    problems: list = field(default_factory=list)
    rejected: Path | None = None


def process(upload: Upload) -> None:
    log.info("upload %s of shop %s started", upload.pk, upload.shop.key)
    close_old_connections()  # none is needed during the import
    try:
        outcome = run(upload)
    except Exception:
        log.exception("upload %s could not be processed", upload.pk)
        outcome = Outcome(Status.FAILED, reasons.OURS)
    except BaseException:  # we are being stopped, for example for a new version: the next worker starts over
        release(upload, status=Status.QUEUED, started_at=None, attempts=F("attempts") - 1)
        raise
    finish(upload, outcome)


def run(upload: Upload) -> Outcome:
    folder = upload.shop.folder
    report, rejected = folder / "import_report.json", folder / "rejected_rows.csv"
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)  # also one that is older than the umask in guard.py
    for leftover in (report, rejected):
        leftover.unlink(missing_ok=True)  # the importer does not always write both
    before = dashboard_version(upload.shop)
    code, output = run_pipeline(command_for(upload))
    outcome = read_outcome(code, output, report, rejected)
    if outcome.status == Status.DONE and dashboard_version(upload.shop) in (None, before):
        outcome.status, outcome.reason = Status.FAILED, reasons.OURS
    if outcome.reason in (reasons.OURS, reasons.TOO_SLOW):
        log.error("upload %s failed with exit code %s:\n%s", upload.pk, code, output[-20_000:])
    return outcome


def command_for(upload: Upload) -> list[str]:
    options, shop = upload.options, upload.shop
    command = [
        sys.executable, str(settings.REPO / "pipeline" / "run_shop.py"), str(Path(upload.file.path).resolve()),
        # One argument each, with "=": a shop may be called "-5" or "--help".
        f"--id={shop.key}", f"--shop={shop.name}", f"--currency={shop.currency}", "--limit-size",
    ]
    if options.get("date_order") in ("dmy", "mdy"):
        command.append(f"--date-order={options['date_order']}")
    if options.get("fill_down_dates"):
        command.append("--fill-down-dates")
    if options.get("skip_bad_rows"):
        command.append("--skip-bad-rows")
    return command


def run_pipeline(command: list[str]) -> tuple[int, str]:
    """Exit code and everything printed."""
    env = {key: value for key, value in os.environ.items()
           if key in PASSED_ON or key.startswith(PASSED_ON_PREFIXES)}
    env["PYTHONUTF8"] = "1"  # it prints Somali and Arabic names
    guard = [sys.executable, str(Path(__file__).with_name("guard.py")), str(TIME_LIMIT)]
    with tempfile.TemporaryFile() as output:
        # Not "with Popen": after Ctrl+C that does not wait until the guard has stopped everything.
        process = subprocess.Popen(guard + command, stdin=subprocess.PIPE, stdout=output, stderr=subprocess.STDOUT,
                                   cwd=settings.REPO, env=env)
        try:
            code = process.wait()
        finally:
            process.stdin.close()
            process.wait()
        output.seek(0)
        return code, output.read().decode("utf-8", errors="replace")


def dashboard_version(shop: Shop) -> int | None:
    """Changes whenever the dashboard is rewritten: meta.json is the last data file export_data.py writes."""
    try:
        (shop.site / "index.html").stat()
        return (shop.site / "data" / "meta.json").stat().st_mtime_ns
    except FileNotFoundError:
        return None


def read_outcome(code: int, output: str, report_path: Path, rejected_path: Path) -> Outcome:
    report = tidy(json.loads(report_path.read_text(encoding="utf-8"))) if report_path.is_file() else {}
    problems = read_problems(rejected_path) if rejected_path.is_file() else []
    outcome = Outcome(Status.FAILED, report=report, problems=problems, rejected=rejected_path if problems else None)
    if code == 0 and report:
        outcome.status = Status.DONE
    elif code == 2 and problems:  # Python itself also exits with 2, for example when given a bad argument
        outcome.status = Status.NEEDS_FIXING
    elif code == STOPPED:
        outcome.reason = reasons.TOO_SLOW
    elif code == 1:
        outcome.reason, outcome.detail = reasons.find_reason(output)
    else:
        outcome.reason = reasons.OURS
    return outcome


def read_problems(path: Path) -> list[dict]:
    problems = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        lines = csv.reader(handle)
        next(lines)  # headings; the shop's own follow ours and may have the same names
        for row, problem, *_ in lines:
            problems.append({"row": int(row), "problem": tidy(problem)})
            if len(problems) == PROBLEMS_SHOWN:
                break
    return problems


def tidy(value):
    """What a report may bring into our database: PostgreSQL refuses NUL, and nobody reads the 10,000th column."""
    if isinstance(value, str):
        return value.replace("\0", "")[:500]
    if isinstance(value, list):
        return [tidy(item) for item in value[:100]]
    if isinstance(value, dict):
        return {tidy(key): tidy(item) for key, item in list(value.items())[:100]}
    return value


def finish(upload: Upload, outcome: Outcome) -> None:
    close_old_connections()
    if outcome.rejected:  # the shop's folder only ever has the latest one
        with outcome.rejected.open("rb") as handle:
            upload.rejected_file.save("rejected.csv", File(handle), save=False)
    if release(upload, status=outcome.status, reason=outcome.reason, reason_detail=outcome.detail,
               report=outcome.report, problems=outcome.problems, rejected_file=upload.rejected_file.name or "",
               finished_at=timezone.now()):
        log.info("upload %s finished: %s", upload.pk, outcome.status)
        delete_old_files(upload.shop)
    else:
        log.warning("upload %s was taken over or deleted while it ran; its result is dropped", upload.pk)
        if upload.rejected_file:
            upload.rejected_file.delete(save=False)


def delete_old_files(shop: Shop) -> None:
    """Sales files hold customers' names and phone numbers, and the shop has the originals: keep only a few.

    What happened to each upload stays on record; only the files go.
    """
    finished = shop.uploads.exclude(status__in=Upload.ACTIVE)
    keep = set(finished.values_list("pk", flat=True)[:KEEP_FILES])
    keep.update(finished.filter(status=Status.DONE).values_list("pk", flat=True)[:1])
    for upload in finished.exclude(pk__in=keep).exclude(file="", rejected_file=""):
        try:
            for stored in (upload.file, upload.rejected_file):
                if stored:
                    stored.delete(save=False)
        except OSError:  # being downloaded right now; the next import tries again
            log.warning("could not delete the files of upload %s", upload.pk, exc_info=True)
            continue
        Upload.objects.filter(pk=upload.pk).update(file="", rejected_file="")
