"""Attacks on the web app. Each test states the safe behaviour; made-up data only."""

import csv
import io
import os
import re
import subprocess
import sys
import tracemalloc
import zipfile
from pathlib import Path

import pytest
from accounts.models import User
from django.conf import settings as project
from django.core import mail
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from openpyxl import Workbook
from shops import people
from shops.models import Invitation, Membership, Shop
from uploads import imports
from uploads.models import Upload

sys.path.insert(0, str(project.REPO / "pipeline"))
import import_shop  # noqa: E402

OWNER, STAFF = Membership.Role.OWNER, Membership.Role.STAFF
PHRASE = "a-long-test-phrase"
SALES = b"Date,Product,Qty,Price\n2026-01-05,Milk,1,2\n"
HOSTILE = "<script>alert(1)</script>\"'><img src=x onerror=alert(2)>"


# --- files made to harm the server ------------------------------------------------------


def workbook(path: Path, change_sheet=lambda xml: xml) -> Path:
    """A small sales book whose sheet XML was edited by hand."""
    book, data = Workbook(), io.BytesIO()
    book.active.append(["Date", "Product", "Qty", "Price"])
    book.active.append(["2026-01-05", "Milk", 1, 2])
    book.save(data)
    with zipfile.ZipFile(data) as source, zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as target:
        for name in source.namelist():
            xml = source.read(name)
            target.writestr(name, change_sheet(xml) if name.endswith("sheet1.xml") else xml)
    return path


def with_doctype(declaration: bytes, cell: bytes):
    def change(xml):
        row = b'<row r="3"><c r="A3" t="inlineStr"><is><t>' + cell + b"</t></is></c></row></sheetData>"
        return xml.replace(b"<worksheet", b"<!DOCTYPE worksheet [" + declaration + b"]><worksheet", 1).replace(
            b"</sheetData>", row)
    return change


def read_or_refuse(path: Path) -> None:
    try:
        import_shop.read_file(path, limit_size=True)
    except import_shop.ImportProblem:
        pass


def test_merged_cells_cannot_fill_the_memory(tmp_path, monkeypatch):
    """A 5 KB file that merges the whole sheet: openpyxl makes an object for each of 17 billion cells."""
    from openpyxl.worksheet import worksheet
    made = 0
    real = worksheet.MergedCell

    def counted(*args, **kwargs):
        nonlocal made
        made += 1
        if made > 20_000:
            pytest.fail("made a cell for every place in the merged area")
        return real(*args, **kwargs)
    monkeypatch.setattr(worksheet, "MergedCell", counted)
    monkeypatch.setattr(import_shop, "MAX_CELLS", 10_000)
    read_or_refuse(workbook(tmp_path / "a.xlsx", lambda xml: xml.replace(
        b"</sheetData>", b'</sheetData><mergeCells count="1"><mergeCell ref="A5:XFD1048576"/></mergeCells>')))


def test_cells_are_counted_while_reading_not_after(tmp_path, monkeypatch):
    """Under MAX_UNZIPPED_BYTES there is room for 40 million empty cells, several GB once read."""
    monkeypatch.setattr(import_shop, "MAX_CELLS", 1_000)
    path = workbook(tmp_path / "a.xlsx", lambda xml: xml.replace(
        b"</sheetData>", (b"<row>" + b"<c/>" * 100 + b"</row>") * 1_000 + b"</sheetData>"))
    read_or_refuse(workbook(tmp_path / "warm-up.xlsx"))
    tracemalloc.start()
    try:
        read_or_refuse(path)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 10_000_000, f"{peak:,} bytes for a file that is refused after 1,000 cells"


def test_a_workbook_that_declares_entities_is_refused(tmp_path):
    """Excel never writes a DOCTYPE. With one, a 25 KB file unpacks under the limit and then grows to gigabytes."""
    path = workbook(tmp_path / "a.xlsx", with_doctype(b'<!ENTITY a "many times">', b"&a;&a;&a;"))
    with pytest.raises(import_shop.ImportProblem):
        import_shop.read_file(path, limit_size=True)


def test_a_workbook_cannot_read_files_of_the_server(tmp_path):
    (tmp_path / "secret.txt").write_text("the-secret")
    address = (tmp_path / "secret.txt").as_uri().encode()
    path = workbook(tmp_path / "a.xlsx", with_doctype(b'<!ENTITY a SYSTEM "' + address + b'">', b"&a;"))
    with pytest.raises(import_shop.ImportProblem) as problem:
        import_shop.read_file(path, limit_size=True)
    assert "the-secret" not in str(problem.value)


def test_a_false_unpacked_size_does_not_pass_the_limit(tmp_path):
    path = workbook(tmp_path / "a.xlsx", lambda xml: xml.replace(b"</sheetData>", b"<row/>" * 100_000 + b"</sheetData>"))
    with zipfile.ZipFile(path) as archive:
        real = archive.getinfo("xl/worksheets/sheet1.xml").file_size
    path.write_bytes(path.read_bytes().replace(real.to_bytes(4, "little"), (900).to_bytes(4, "little")))
    with pytest.raises(import_shop.ImportProblem, match="could not be read"):
        import_shop.read_file(path, limit_size=True)


def test_very_wide_files_do_not_keep_a_worker_busy(tmp_path, monkeypatch):
    """The heading search cleans every known name again for every cell: 15 minutes of work fit in a small file."""
    calls, real = 0, import_shop.simplify

    def counted(value):
        nonlocal calls
        calls += 1
        return real(value)
    monkeypatch.setattr(import_shop, "simplify", counted)
    path = tmp_path / "a.csv"
    path.write_text((",".join(f"c{n}" for n in range(500)) + "\n") * 20)
    with pytest.raises(import_shop.ImportProblem):
        import_shop.build(import_shop.read_file(path, limit_size=True), "Shop")
    assert calls < 5 * 500 * 20


def test_a_small_file_does_not_make_a_huge_download(tmp_path):
    """Excel stores a repeated text once; rejected_rows.csv repeats it, twice when it is the reason too."""
    book = Workbook(write_only=True)
    sheet = book.create_sheet()
    sheet.append(["Date", "Product", "Qty", "Price"])
    for _ in range(1_000):
        sheet.append(["x" * 2_000, "Milk", 1, 1])
    book.save(tmp_path / "a.xlsx")
    import_shop.main([str(tmp_path / "a.xlsx"), "--shop", "Shop", "--out", str(tmp_path), "--limit-size"])
    assert (tmp_path / "rejected_rows.csv").stat().st_size < 50 * (tmp_path / "a.xlsx").stat().st_size


def test_a_column_called_row_does_not_break_the_list_of_problems(tmp_path):
    (tmp_path / "a.csv").write_text("Date,Product,Qty,Price,row\nbad,Milk,1,1,shelf\n")
    import_shop.main([str(tmp_path / "a.csv"), "--shop", "Shop", "--out", str(tmp_path)])
    with (tmp_path / "rejected_rows.csv").open(encoding="utf-8-sig", newline="") as handle:
        assert len(list(csv.reader(handle))) == 2
    assert [problem["row"] for problem in imports.read_problems(tmp_path / "rejected_rows.csv")] == [2]


def test_the_import_gets_no_secrets_it_does_not_need(monkeypatch):
    monkeypatch.setenv("EMAIL_HOST_PASSWORD", "mail-secret")
    monkeypatch.setenv("SOME_CLOUD_TOKEN", "cloud-secret")
    monkeypatch.setenv("PGHOST", "db.example")
    _, output = imports.run_pipeline([sys.executable, "-c", "import os; print(dict(os.environ))"])
    assert "db.example" in output and "mail-secret" not in output and "cloud-secret" not in output


# --- using up what everyone shares ------------------------------------------------------


def test_visitors_cannot_send_huge_requests_to_any_page(client, db, settings, monkeypatch):
    """The CSRF check stores the whole body on disk first, on every page that does not look at its size."""
    settings.MAX_UPLOAD_BYTES = 1024 * 1024
    monkeypatch.setattr("django.http.request.HttpRequest._load_post_and_files", lambda self: pytest.fail("read the body"))
    huge = SimpleUploadedFile("a.csv", b"a" * 2_000_000)
    assert Client(enforce_csrf_checks=True).post("/account/login/", {"file": huge}).status_code == 413


def test_one_person_cannot_fill_the_queue_with_many_shops(client, make_shop):
    _, user = make_shop()
    client.force_login(user)
    for number in range(20):
        client.post("/shops/new/", {"name": f"Shop {number}", "currency": "USD"})
    for shop in Shop.objects.all():
        client.post(f"/shops/{shop.id}/uploads/new/", {"file": SimpleUploadedFile("a.csv", SALES)})
    assert 0 < Upload.objects.filter(uploaded_by=user, status=Upload.Status.QUEUED).count() < 20


def test_a_body_without_a_length_is_not_read(client, make_shop):
    """A chunked request has no Content-Length, so the size check cannot see it."""
    shop, user = make_shop()
    client.force_login(user)
    body = b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.csv"\r\n\r\n' + SALES + b"\r\n--b--\r\n"
    address, kind = f"/shops/{shop.id}/uploads/new/", "multipart/form-data; boundary=b"
    assert client.post(address, body, content_type=kind, CONTENT_LENGTH="").status_code == 200
    assert not shop.uploads.exists()
    assert client.post(address, body, content_type=kind).status_code == 302  # the same body is good otherwise


# --- who may see what -------------------------------------------------------------------


@pytest.fixture
def full_shop(make_shop):
    """A shop with a dashboard, a member, an invitation and an upload, and every address under it."""
    shop, owner = make_shop()
    (shop.site / "data").mkdir(parents=True)
    (shop.site / "index.html").write_text("page")
    (shop.site / "data" / "meta.json").write_text("{}")
    member = Membership.objects.create(shop=shop, role=OWNER, user=User.objects.create_user("second@example.com", PHRASE))
    invitation = Invitation.objects.create(shop=shop, email="friend@example.com", invited_by=owner)
    upload = Upload.objects.create(shop=shop, original_name="a.csv", file=ContentFile(SALES, "a.csv"),
                                   status=Upload.Status.NEEDS_FIXING, report={"rows_imported": 1})
    upload.rejected_file.save("r.csv", ContentFile(b"row,problem"))
    paths = ["", "edit/", "people/", "dashboard/", "dashboard/data/meta.json", f"people/{member.id}/role/",
             f"people/{member.id}/remove/", f"people/invitations/{invitation.id}/cancel/", "uploads/", "uploads/new/",
             f"uploads/{upload.id}/", f"uploads/{upload.id}/rows/", f"uploads/{upload.id}/continue/"]
    return shop, owner, member, [f"/shops/{shop.id}/{path}" for path in paths]


def assert_shut_out(client, shop, urls):
    before = (shop.memberships.count(), shop.invitations.count(), shop.uploads.count())
    for url in urls:
        for method in ("get", "head", "post", "put", "patch", "delete", "options"):
            response = getattr(client, method)(url)
            assert response.status_code in (404, 405), (method, url, response.status_code)
            assert shop.name.encode() not in response.content
    assert before == (shop.memberships.count(), shop.invitations.count(), shop.uploads.count())


def test_a_removed_person_loses_everything_at_once(client, full_shop):
    shop, owner, member, urls = full_shop
    client.force_login(member.user)
    assert client.get(urls[0]).status_code == 200
    people.remove(owner, shop.id, member.id)
    assert_shut_out(client, shop, urls)  # in the session that was already open


def test_a_superuser_sees_no_shop(client, full_shop):
    shop, _, _, urls = full_shop
    client.force_login(User.objects.create_superuser("root@example.com", PHRASE))
    assert_shut_out(client, shop, urls)


def test_method_override_headers_do_nothing(client, full_shop):
    shop, owner, member, _ = full_shop
    client.force_login(owner)
    response = client.get(f"/shops/{shop.id}/people/{member.id}/remove/?_method=POST",
                          headers={"X-HTTP-Method-Override": "POST"})
    assert response.status_code == 405 and shop.memberships.count() == 2


@pytest.mark.parametrize("path", ["/shops/", "/shops/new/", "/account/password/", "/shops/{}/", "/shops/{}/edit/",
                                  "/shops/{}/people/", "/shops/{}/uploads/", "/shops/{}/uploads/new/"])
def test_private_pages_are_not_kept_by_the_browser(client, make_shop, path):
    """Shops share computers: after signing out, the back button must not show the pages again."""
    shop, user = make_shop()
    client.force_login(user)
    response = client.get(path.format(shop.id))
    assert response.status_code == 200 and "no-store" in response.get("Cache-Control", "")


# --- accounts ---------------------------------------------------------------------------


def test_nobody_can_lock_an_owner_out(client, db):
    """Failing on purpose blocks sign-in; asking for sign-up emails must not block the way back as well."""
    User.objects.create_user("owner@example.com", PHRASE)
    attacker = Client(REMOTE_ADDR="10.6.6.6")
    for _ in range(6):
        attacker.post("/account/login/", {"username": "owner@example.com", "password": "wrong"})
        attacker.post("/account/signup/", {"email": "owner@example.com"})
    mail.outbox.clear()
    signed_in = client.post("/account/login/", {"username": "owner@example.com", "password": PHRASE}).status_code == 302
    client.post("/account/password/reset/", {"email": "owner@example.com"})
    assert signed_in or any("/account/password/reset/" in message.body for message in mail.outbox)


def test_a_reset_link_works_once_and_not_after_a_change(client, db):
    user = User.objects.create_user("owner@example.com", PHRASE)
    for _ in range(2):
        client.post("/account/password/reset/", {"email": user.email})
    links = [re.search(r"http://testserver(\S+)", message.body)[1] for message in mail.outbox]
    form = client.get(links[0]).url
    new = {"new_password1": "another-long-phrase", "new_password2": "another-long-phrase"}
    assert client.post(form, new).status_code == 302
    for link in links:
        assert b"no longer works" in Client().get(link).content
    client.post(form, {"new_password1": "a-third-long-phrase", "new_password2": "a-third-long-phrase"})
    user.refresh_from_db()
    assert user.check_password("another-long-phrase")


def test_signing_in_starts_a_new_session(client, db):
    User.objects.create_user("owner@example.com", PHRASE)
    session = client.session
    session["planted"] = "x"
    session.save()
    client.cookies[project.SESSION_COOKIE_NAME] = planted = session.session_key
    client.post("/account/login/", {"username": "owner@example.com", "password": PHRASE})
    mine = client.cookies[project.SESSION_COOKIE_NAME].value
    assert mine != planted
    assert Client(headers={"cookie": f"{project.SESSION_COOKIE_NAME}={planted}"}).get("/shops/").status_code == 302
    client.post("/account/logout/")
    assert Client(headers={"cookie": f"{project.SESSION_COOKIE_NAME}={mine}"}).get("/shops/").status_code == 302


def test_emailed_links_cannot_point_to_another_site(client, db, settings):
    settings.ALLOWED_HOSTS = ["shop.example"]
    User.objects.create_user("owner@example.com", PHRASE)
    for headers in ({"host": "bad.example"}, {"host": "shop.example@bad.example"}, {"host": "shop.example.bad.example"}):
        assert client.post("/account/password/reset/", {"email": "owner@example.com"}, headers=headers).status_code == 400
    assert not mail.outbox
    client.post("/account/password/reset/", {"email": "owner@example.com"},
                headers={"host": "shop.example", "x-forwarded-host": "bad.example"})
    assert "http://shop.example/" in mail.outbox[0].body and "bad.example" not in mail.outbox[0].body


@pytest.mark.parametrize("email", ["a@example.com\nBcc: b@example.com", "a@example.com\r\nBcc: b@example.com",
                                   "a@example.com,b@example.com", "A <a@example.com>"])
def test_an_email_address_cannot_add_recipients(client, db, email):
    for path in ("/account/signup/", "/account/password/reset/"):
        assert client.post(path, {"email": email}).status_code == 200
    assert not mail.outbox


@pytest.mark.parametrize("target", ["https://bad.example/", "//bad.example/", "/\\bad.example/", "\\\\bad.example",
                                    "javascript:alert(1)", "https:bad.example", "\t//bad.example", "///bad.example"])
def test_no_redirect_to_other_sites(client, db, target):
    User.objects.create_user("owner@example.com", PHRASE)
    response = client.post("/i18n/setlang/", {"language": "so", "next": target}, headers={"referer": "https://bad.example/"})
    assert response.url == "/"
    credentials = {"username": "owner@example.com", "password": PHRASE}
    assert client.post("/account/login/", {**credentials, "next": target}).url == "/shops/"


# --- what a shop's words may do in a page ------------------------------------------------


@pytest.mark.parametrize("language", ["en", "so"])
def test_names_and_messages_never_become_html(client, make_shop, language):
    shop, user = make_shop(HOSTILE)
    friend_shop, friend = make_shop(HOSTILE, "friend@example.com")
    people.invite(friend, friend_shop.id, user.email, STAFF)
    done, failed = (Upload.objects.create(shop=shop, original_name=HOSTILE, status=status, **fields) for status, fields in (
        (Upload.Status.DONE, {
            "report": {"rows_read": 1, "revenue": HOSTILE, "currency": HOSTILE, "warnings": [
                HOSTILE, f"Only the sheet '{HOSTILE}' was imported. These also look like sales: {HOSTILE}."]},
            "problems": [{"row": HOSTILE, "problem": f"date '{HOSTILE}' is not a date"}]}),
        (Upload.Status.FAILED, {"reason": "currency_mix", "reason_detail": HOSTILE})))
    client.force_login(user)
    client.post("/i18n/setlang/", {"language": language})
    base = f"/shops/{shop.id}/"
    for path in ("/shops/", base, base + "edit/", base + "people/", base + "uploads/", f"{base}uploads/{done.id}/",
                 f"{base}uploads/{failed.id}/", f"/{HOSTILE}/", f"/shops/?{HOSTILE}"):
        page = client.get(path).content.decode()
        assert f'<html lang="{language}">' in page
        assert "<script" not in page and "<img" not in page, path


def test_the_dashboard_never_builds_html_from_text():
    code = (project.REPO / "dashboard" / "app.js").read_text(encoding="utf-8")
    code = re.sub(r"/\*.*?\*/|^\s*//.*$", "", code, flags=re.DOTALL | re.MULTILINE)
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|srcdoc|\beval\(|new Function|DOMParser"
                         r"|createContextualFragment|setHTML", code)


@pytest.mark.parametrize("path", ["/", "/account/login/", "/account/signup/", "/shops/", "/shops/{}/uploads/new/"])
def test_pages_have_a_content_policy(client, make_shop, path):
    shop, user = make_shop()
    if path.startswith("/shops/"):
        client.force_login(user)
    policy = client.get(path.format(shop.id)).get("Content-Security-Policy", "")
    assert re.search(r"(default|script)-src '(self|none)'", policy) and "unsafe" not in policy


# --- settings outside development -------------------------------------------------------


def production(code: str, **env) -> subprocess.CompletedProcess:
    clean = {key: value for key, value in os.environ.items() if not key.startswith("DUKAAN_")}
    return subprocess.run([sys.executable, "-c", code], cwd=project.BASE_DIR, capture_output=True, text=True, check=False,
                          env={**clean, "DUKAAN_ALLOWED_HOSTS": "shop.example", "DUKAAN_SECRET_KEY": "k3y-" * 20,
                               "DUKAAN_EMAIL_HOST": "smtp.example", "DUKAAN_EMAIL_FROM": "dukaan@shop.example",
                               "DJANGO_SETTINGS_MODULE": "dukaan_web.settings", **env})


def test_production_settings():
    result = production("""
from django.conf import settings as s
print(s.DEBUG, s.SESSION_COOKIE_SECURE, s.CSRF_COOKIE_SECURE, s.SECURE_SSL_REDIRECT, s.SESSION_COOKIE_HTTPONLY,
      s.SECURE_HSTS_SECONDS > 0, s.ALLOWED_HOSTS)""")
    assert result.stdout.strip() == "False True True True True True ['shop.example']", result.stderr


@pytest.mark.parametrize("key", ["x", "development-only-not-a-secret"])
def test_production_refuses_a_guessable_secret_key(key):
    """Whoever knows the key can sign a sign-up link for any address, and so accept its invitations."""
    result = production("import dukaan_web.settings", DUKAAN_SECRET_KEY=key)
    assert result.returncode != 0 and "DUKAAN_SECRET_KEY" in result.stderr


def test_production_does_not_print_emailed_links():
    """The development mail backend writes sign-up and password links to the server's log."""
    result = production("from django.conf import settings; print(settings.EMAIL_BACKEND)")
    assert result.returncode != 0 or "console" not in result.stdout
