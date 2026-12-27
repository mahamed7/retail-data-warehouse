"""Uploads: the form, the queue, the worker and who may see what. Everything after the importer is faked here;
check_upload_end_to_end.py does the whole path with PostgreSQL in CI."""

import io
import os
import subprocess
import sys
import time
import uuid
import zipfile
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import Client
from django.utils import timezone
from openpyxl import Workbook
from shops.models import Membership, Shop
from uploads import guard, imports, reasons
from uploads.models import Upload

REPO = Path(__file__).resolve().parents[2]
GOOD = (REPO / "examples" / "shop_sales.csv").read_bytes()
MISTAKES = (REPO / "examples" / "shop_sales_with_mistakes.csv").read_bytes()
Status = Upload.Status


@pytest.fixture
def shop(client, make_shop):
    shop, user = make_shop()
    client.force_login(user)
    return shop


@pytest.fixture
def add(shop):
    def add(content=GOOD, name="sales.csv", to=None, **fields):
        return Upload.objects.create(shop=to or shop, file=ContentFile(content, name), original_name=name, **fields)
    return add


@pytest.fixture
def pipeline(settings, tmp_path):
    """A run_shop.py that really imports the file, but only pretends to load it and build the dashboard."""
    (tmp_path / "pipeline").mkdir()
    (tmp_path / "pipeline" / "run_shop.py").write_text(f"""
import argparse, os, sys
from pathlib import Path
sys.path.insert(0, {str(REPO / "pipeline")!r})
import import_shop
parser = argparse.ArgumentParser()
import_shop.add_import_arguments(parser)
parser.add_argument("--id")
args = parser.parse_args()
args.out = Path({str(tmp_path / "shops")!r}) / args.id
code = import_shop.run(args)
if code:
    sys.exit(code)
data = args.out / "site" / "data"
data.mkdir(parents=True, exist_ok=True)
(data / "meta.json").write_text(args.shop, encoding="utf-8")
(data.parent / "index.html").write_text("page")
""", encoding="utf-8")
    settings.REPO = tmp_path


def fake(monkeypatch, code, output="", write=lambda folder: None):
    """Replace the whole subprocess."""
    commands = []

    def run(command):
        commands.append(command)
        folder = imports.settings.SHOPS_DIR / next(a for a in command if a.startswith("--id=")).removeprefix("--id=")
        folder.mkdir(parents=True, exist_ok=True)
        write(folder)
        return code, output
    monkeypatch.setattr(imports, "run_pipeline", run)
    return commands


def work():
    call_command("run_imports", "--once", stdout=io.StringIO())


def url(shop, upload=None, action=""):
    return f"/shops/{shop.id}/uploads/" + (f"{upload.id}/" if upload else "") + action


def send(client, shop, content=GOOD, name="sales.csv", **options):
    return client.post(url(shop, action="new/"), {"file": SimpleUploadedFile(name, content), **options})


def xlsx(*rows) -> bytes:
    book, data = Workbook(), io.BytesIO()
    for row in rows:
        book.active.append(row)
    book.save(data)
    return data.getvalue()


# --- the form ---------------------------------------------------------------------------


def test_upload_is_only_queued(client, shop):
    response = send(client, shop, name="My <b>sales.csv", date_order="dmy", fill_down_dates="on")
    upload = shop.uploads.get()
    assert response.status_code == 302 and response.url == url(shop, upload)
    assert upload.status == Status.QUEUED and upload.uploaded_by.email == "owner@example.com"
    assert upload.options == {"date_order": "dmy", "fill_down_dates": True}
    assert Path(upload.file.path).read_bytes() == GOOD and "sales" not in Path(upload.file.path).name
    page = client.get(response.url)
    assert page["Refresh"] == "5"
    for text in (page.content.decode(), client.get(url(shop)).content.decode()):
        assert "My &lt;b&gt;sales.csv" in text and "<b>sales" not in text


def test_excel_is_accepted(client, shop):
    assert send(client, shop, xlsx(["Date"]), "SALES.XLSX").status_code == 302
    assert shop.uploads.get().file.name.endswith(".xlsx")


OTHER_ZIP = io.BytesIO()
with zipfile.ZipFile(OTHER_ZIP, "w") as archive:
    archive.writestr("run.exe", "x")


@pytest.mark.parametrize(("name", "content", "message"), [
    ("a.xls", b"anything", "old Excel file"),
    ("a.xlsx", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1 locked", "protected with a password"),
    ("a.xlsx", GOOD, "not a file we can read"),
    ("a.xlsx", OTHER_ZIP.getvalue(), "not a file we can read"),
    ("a.csv", OTHER_ZIP.getvalue(), "not a file we can read"),
    ("a.csv", b"Date,Product\0", "not a file we can read"),
    ("a.html", GOOD, "not a file we can read"),
    ("a.csv", b"", "empty"),
])
def test_other_files_are_refused(client, shop, name, content, message):
    response = send(client, shop, content, name)
    assert response.status_code == 200 and message in response.content.decode()
    assert not shop.uploads.exists()


def test_size_limit(client, shop, settings, monkeypatch):
    settings.MAX_UPLOAD_BYTES = 1024 * 1024
    assert "limit is 1 MB" in send(client, shop, b"a" * (1024 * 1024 + 1)).content.decode()
    # Far too large is refused without reading the body, so before the CSRF check as well.
    monkeypatch.setattr("django.http.request.HttpRequest._load_post_and_files", lambda self: pytest.fail("read the body"))
    response = send(client, shop, b"a" * 2_000_000)
    assert response.status_code == 413 and "limit is 1 MB" in response.content.decode()
    assert not shop.uploads.exists()


def test_one_shop_cannot_fill_the_queue(client, shop, add):
    for _ in range(imports.MAX_WAITING):
        add()
    assert "already waiting" in send(client, shop).content.decode()
    assert shop.uploads.count() == imports.MAX_WAITING


def test_one_person_cannot_fill_it_with_many_shops(client, shop, make_shop, monkeypatch):
    monkeypatch.setattr(imports, "MAX_WAITING_PER_PERSON", 2)
    second, _ = make_shop("Second shop")
    third, _ = make_shop("Third shop")
    assert [send(client, each).status_code for each in (shop, second, third)] == [302, 302, 200]
    assert "2 files are already waiting" in send(client, third).content.decode()
    other, colleague = make_shop("Other shop", "other@example.com")
    client.force_login(colleague)
    assert send(client, other).status_code == 302


def test_changes_need_post_and_a_csrf_token(shop, add):
    client = Client(enforce_csrf_checks=True)
    client.force_login(shop.members.get())
    upload = add(status=Status.NEEDS_FIXING, report={"rows_imported": 1})
    assert client.get(url(shop, upload, "continue/")).status_code == 405
    assert client.post(url(shop, upload, "continue/")).status_code == 403
    assert send(client, shop).status_code == 403
    page = client.get(url(shop, action="new/"))
    assert send(client, shop, csrfmiddlewaretoken=page.context["csrf_token"]).status_code == 302


# --- who may see what -------------------------------------------------------------------


def test_nobody_reaches_another_shops_uploads(client, shop, add, make_shop):
    theirs, _ = make_shop("Other shop", "other@example.com")
    upload = add(MISTAKES, to=theirs, status=Status.NEEDS_FIXING, report={"rows_imported": 1})
    upload.rejected_file.save("r.csv", ContentFile(b"row,problem"))
    for through in (theirs, shop):  # their shop, and their upload through my own shop
        assert client.get(url(through, upload)).status_code == 404
        assert client.get(url(through, upload, "rows/")).status_code == 404
        assert client.post(url(through, upload, "continue/")).status_code == 404
    assert client.get(url(theirs)).status_code == 404
    assert client.get(url(theirs, action="new/")).status_code == 404
    assert send(client, theirs).status_code == 404
    assert client.get(f"{url(shop)}{uuid.uuid4()}/").status_code == 404
    assert Upload.objects.count() == 1

    client.logout()
    for action in ("", "rows/"):
        assert client.get(url(theirs, upload, action)).url.startswith("/account/login/")
    assert send(client, theirs).url.startswith("/account/login/")
    client.force_login(theirs.members.get())
    assert client.get(url(theirs, upload, "rows/")).status_code == 200


def test_staff_may_upload(client, make_shop):
    shop, staff = make_shop(role=Membership.Role.STAFF)
    client.force_login(staff)
    assert send(client, shop).status_code == 302


# --- the worker, with the real importer -------------------------------------------------


def test_good_file_updates_the_dashboard(client, shop, pipeline):
    Shop.objects.filter(pk=shop.pk).update(name="-5% \u062f\u0643\u0627\u0646")
    send(client, shop)
    work()
    upload = shop.uploads.get()
    assert upload.status == Status.DONE, upload.reason
    assert (shop.site / "data" / "meta.json").read_text(encoding="utf-8") == "-5% \u062f\u0643\u0627\u0646"
    assert upload.report["rows_imported"] > 0 and upload.problems == [] and upload.finished_at
    page = client.get(url(shop, upload))
    assert "Refresh" not in page and "Your dashboard now shows this file" in page.content.decode()
    assert client.get(url(shop, upload, "rows/")).status_code == 404


def test_rows_with_mistakes_can_be_left_out(client, shop, pipeline):
    send(client, shop, MISTAKES + b"05/01/2026,2006,=cmd|x,Groceries,two,1,1,1,@a,+1,Cash,Main Branch,Paid\n")
    work()
    first = shop.uploads.get()
    assert first.status == Status.NEEDS_FIXING and not shop.site.exists()
    assert [p["row"] for p in first.problems] == [6, 7, 8, 9, 10, 11]
    text = client.get(url(shop, first)).content.decode()
    assert "Row 6:" in text and "31/02/2026" in text and "Leave these rows out and continue" in text

    download = client.get(url(shop, first, "rows/"))
    assert download["Content-Disposition"] == 'attachment; filename="rows-to-fix.csv"'
    body = b"".join(download.streaming_content).decode("utf-8-sig")
    assert "'=cmd|x" in body and ",=" not in body and ",@" not in body and ",+" not in body

    response = client.post(url(shop, first, "continue/"))
    second = shop.uploads.first()
    assert second != first and response.url == url(shop, second) and second.options == {"skip_bad_rows": True}
    client.post(url(shop, first, "continue/"))  # a double click
    assert shop.uploads.count() == 2
    work()
    second.refresh_from_db()
    assert second.status == Status.DONE and len(second.problems) == 6
    assert "Rows left out" in client.get(url(shop, second)).content.decode()
    first.refresh_from_db()
    assert first.status == Status.NEEDS_FIXING


@pytest.mark.parametrize(("content", "shown"), [
    (b"Name,Sum\na,1\n", "could not find a column for: date, product, quantity, price or total"),
    (b"Date,Product,Qty,Price\n2026-01-05,Milk,1,5 SLSH\n", "amounts in the file are in SLSH"),
    (b"Date,Product,Qty,Price\nTotal,,,\n", "found no sales we could use"),
    (b"Date,Product,Qty,Price\n25/03/2025,Milk,1,1\n03/25/2025,Milk,1,1\n", "first and others month first"),
])
def test_unusable_file_is_explained_without_command_line_words(client, shop, pipeline, content, shown):
    shop.folder.mkdir(parents=True)  # what an earlier upload left
    (shop.folder / "import_report.json").write_text('{"rows_read": 987654}')
    (shop.folder / "rejected_rows.csv").write_text("row,problem\n77,old mistake\n")
    send(client, shop, content)
    work()
    upload = shop.uploads.get()
    text = client.get(url(shop, upload)).content.decode()
    assert upload.status == Status.FAILED and shown in text
    assert "--" not in text.replace("<!--", "") and "987654" not in text and "old mistake" not in text


# --- the worker, with the subprocess faked ----------------------------------------------


@pytest.mark.parametrize("code", [0, 1, 2, -9, 120])
def test_unexpected_ends_are_our_fault_and_only_logged(client, shop, add, monkeypatch, caplog, code):
    """Also exit code 0 without a new dashboard, and 2 without a list of rows (a bad argument gives that)."""
    def leave_old_dashboard(folder):
        (folder / "import_report.json").write_text('{"rows_read": 3}')
    (shop.site / "data").mkdir(parents=True)
    (shop.site / "data" / "meta.json").write_text("old")
    (shop.site / "index.html").write_text("old")
    fake(monkeypatch, code, "Traceback: secret detail", leave_old_dashboard)
    upload = add()
    work()
    upload.refresh_from_db()
    assert (upload.status, upload.reason) == (Status.FAILED, reasons.OURS)
    text = client.get(url(shop, upload)).content.decode()
    assert "on our side" in text and "secret detail" not in text
    assert "secret detail" in caplog.text


def test_time_limit_is_explained(client, shop, add, monkeypatch):
    fake(monkeypatch, guard.STOPPED)
    upload = add()
    work()
    assert "took too long" in client.get(url(shop, upload)).content.decode()


def test_crash_in_the_worker_does_not_leave_it_running(shop, add, monkeypatch):
    monkeypatch.setattr(imports, "run_pipeline", lambda command: 1 / 0)
    upload = add()
    work()
    upload.refresh_from_db()
    assert upload.status == Status.FAILED


def test_command_has_no_shell_and_no_loose_values(shop, add, monkeypatch):
    commands = fake(monkeypatch, 1)
    Shop.objects.filter(pk=shop.pk).update(name="--help", currency="SLSH")
    add(options={"date_order": "--map", "fill_down_dates": True, "skip_bad_rows": True})
    work()
    assert commands[0][1] == str(REPO / "pipeline" / "run_shop.py")
    assert commands[0][3:] == [f"--id={shop.key}", "--shop=--help", "--currency=SLSH", "--limit-size",
                               "--fill-down-dates", "--skip-bad-rows"]


def test_one_import_per_shop_at_a_time(shop, add, make_shop):
    other, _ = make_shop("Other shop", "other@example.com")
    first, second, theirs = add(), add(), add(to=other)
    assert imports.claim() == first
    assert imports.claim() == theirs  # not second: its shop is busy
    assert imports.claim() is None
    with pytest.raises(IntegrityError), transaction.atomic():  # the database refuses it too
        Upload.objects.filter(pk=second.pk).update(status=Status.RUNNING)


def test_somebody_with_many_files_does_not_go_first_every_time(shop, add, make_shop):
    busy = shop.members.get()
    mine = [add(to=each, uploaded_by=busy) for each in (shop, make_shop("Second")[0], make_shop("Third")[0])]
    other, person = make_shop("Other shop", "other@example.com")
    theirs = [add(to=other, uploaded_by=person), add(to=other, uploaded_by=person)]
    order = []
    while upload := imports.claim():
        order.append(upload)
        imports.release(upload, status=Status.DONE)
    assert order == [mine[0], theirs[0], mine[1], theirs[1], mine[2]]


def test_files_of_one_shop_stay_in_order(shop, add, make_shop):
    """The last file stays on the dashboard, so it must also be the last one imported."""
    _, colleague = make_shop("Other shop", "other@example.com")
    add(uploaded_by=shop.members.get(), status=Status.DONE, started_at=timezone.now())
    older, _newer = add(uploaded_by=shop.members.get()), add(uploaded_by=colleague)
    assert imports.claim() == older


def test_losing_the_race_for_a_shop_is_not_an_error(shop, add, monkeypatch):
    """Another worker starts a file of the shop between our look and our claim."""
    first, second = add(), add()

    def other_worker_first():
        Upload.objects.filter(pk=second.pk).update(status=Status.RUNNING, started_at=timezone.now())
        return transaction.atomic()
    monkeypatch.setattr(imports, "transaction", SimpleNamespace(atomic=other_worker_first))
    assert imports.claim() is None
    first.refresh_from_db()
    assert first.status == Status.QUEUED


def test_abandoned_upload_is_tried_once_more(shop, add):
    upload = add()
    recent = imports.claim()
    imports.recover_abandoned()
    assert Upload.objects.get().status == Status.RUNNING  # may still be alive
    for expected in (Status.QUEUED, Status.FAILED):
        Upload.objects.update(started_at=timezone.now() - imports.ABANDONED_AFTER - timedelta(seconds=1))
        imports.recover_abandoned()
        assert Upload.objects.get().status == expected
        imports.claim()
    imports.finish(recent, imports.Outcome(Status.DONE))  # the first worker wakes up after all
    upload.refresh_from_db()
    assert upload.status == Status.FAILED


def test_stopping_the_worker_puts_the_import_back(shop, add, monkeypatch):
    def interrupted(command):
        raise KeyboardInterrupt
    monkeypatch.setattr(imports, "run_pipeline", interrupted)
    upload = add()
    call_command("run_imports", "--once", stdout=io.StringIO(), stderr=io.StringIO())
    upload.refresh_from_db()
    assert (upload.status, upload.attempts) == (Status.QUEUED, 0)


def test_old_file_cannot_replace_a_newer_one(client, shop, add):
    old = add(MISTAKES, status=Status.NEEDS_FIXING, report={"rows_imported": 4})
    add(status=Status.DONE)
    assert "Leave these rows out" not in client.get(url(shop, old)).content.decode()
    response = client.post(url(shop, old, "continue/"), follow=True)
    assert "cannot be continued" in response.content.decode() and shop.uploads.count() == 2


def test_only_the_last_files_are_kept(client, shop, add, make_shop):
    other, _ = make_shop("Other shop", "other@example.com")
    theirs = add(to=other, status=Status.FAILED)
    replaced, on_dashboard = add(status=Status.DONE), add(status=Status.DONE)
    replaced.rejected_file.save("r.csv", ContentFile(b"x"))
    recent = [add(status=Status.FAILED) for _ in range(imports.KEEP_FILES)]
    waiting = add()
    paths = [Path(replaced.file.path), Path(replaced.rejected_file.path)]
    imports.delete_old_files(shop)
    assert not any(path.exists() for path in paths)
    assert all(Path(u.file.path).exists() for u in (theirs, on_dashboard, *recent, waiting))
    assert client.get(url(shop, replaced)).status_code == 200  # the record stays
    assert client.get(url(shop, replaced, "rows/")).status_code == 404


def test_reports_are_made_safe_for_the_database():
    assert imports.tidy({"a\0": ["x\0" + "y" * 900] * 900, "n": 3}) == {"a": ["x" + "y" * 499] * 100, "n": 3}


# --- the guard --------------------------------------------------------------------------

GRANDCHILD = """
import subprocess, sys
subprocess.Popen([sys.executable, "-c", '''
import pathlib, sys, time
while True:
    pathlib.Path(sys.argv[1]).write_text(str(time.time())); time.sleep(0.05)
''', sys.argv[1]]).wait()
"""


def assert_silent(beat: Path):
    seen = beat.read_text()
    time.sleep(0.5)
    assert beat.read_text() == seen, "the grandchild is still running"


def wait_for(beat: Path):
    deadline = time.monotonic() + 20
    while not (beat.exists() and beat.read_text()):
        assert time.monotonic() < deadline
        time.sleep(0.05)


def test_guard_passes_the_exit_code_and_output_and_hides_the_secret(monkeypatch):
    monkeypatch.setenv("DUKAAN_SECRET_KEY", "s3cret")
    script = "import os, sys; print('\u0634\u0627\u0647', os.environ.get('DUKAAN_SECRET_KEY')); sys.exit(2)"
    assert imports.run_pipeline([sys.executable, "-c", script]) == (2, f"\u0634\u0627\u0647 None{os.linesep}")


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux has this limit")
def test_running_out_of_memory_is_a_plain_failure(client, shop, add, monkeypatch):
    script = "import sys; print('started'); x = bytearray(int(sys.argv[1])); print('got it all')"
    enough, too_much = guard.MEMORY_LIMIT // 4, guard.MEMORY_LIMIT + 1
    assert imports.run_pipeline([sys.executable, "-c", script, str(enough)])[0] == 0
    code, output = imports.run_pipeline([sys.executable, "-c", script, str(too_much)])
    assert code == 1 and "MemoryError" in output and "got it all" not in output
    monkeypatch.setattr(imports, "command_for", lambda upload: [sys.executable, "-c", script, str(too_much)])
    upload = add()
    work()
    upload.refresh_from_db()
    assert (upload.status, upload.reason) == (Status.FAILED, reasons.OURS)


@pytest.mark.skipif(os.name == "nt", reason="Windows has other file permissions")
def test_only_our_own_user_can_read_a_shops_folder(client, shop, pipeline):
    shop.folder.mkdir(parents=True)
    shop.folder.chmod(0o755)
    send(client, shop, MISTAKES)
    work()
    assert shop.folder.stat().st_mode & 0o077 == 0
    assert (shop.folder / "rejected_rows.csv").stat().st_mode & 0o077 == 0
    assert Path(shop.uploads.get().rejected_file.path).stat().st_mode & 0o077 == 0


def test_time_limit_stops_the_whole_tree(tmp_path, monkeypatch):
    monkeypatch.setattr(imports, "TIME_LIMIT", 3)
    code, _ = imports.run_pipeline([sys.executable, "-c", GRANDCHILD, str(tmp_path / "beat")])
    assert code == guard.STOPPED
    assert_silent(tmp_path / "beat")


def test_a_killed_worker_takes_its_import_with_it(tmp_path):
    beat = tmp_path / "beat"
    worker = subprocess.Popen([sys.executable, "-c", f"""
import subprocess, sys
subprocess.Popen([sys.executable, {guard.__file__!r}, "60", sys.executable, "-c", {GRANDCHILD!r}, {str(beat)!r}],
                 stdin=subprocess.PIPE).wait()
"""])
    try:
        wait_for(beat)
    finally:
        worker.kill()
        worker.wait()
    time.sleep(2)
    assert_silent(beat)
