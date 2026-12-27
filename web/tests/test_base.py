import os
import subprocess
import sys
import uuid

import pytest
from accounts.models import User
from django.conf import settings
from django.http import Http404
from shops.access import get_shop
from shops.models import Membership, Shop


def test_home_is_public_and_shops_are_not(client, db):
    assert client.get("/").status_code == 200
    response = client.get("/shops/")
    assert response.status_code == 302 and response.url.startswith("/account/login/")


def test_email_is_one_account_however_it_is_typed(client, db):
    User.objects.create_user(" Owner@Example.com", "a-long-test-phrase")
    assert client.login(username="OWNER@example.com", password="a-long-test-phrase")


@pytest.mark.parametrize("path", ["/shops/{}/", "/shops/{}/uploads/"])
def test_only_members_can_open_a_shop(client, make_shop, path):
    mine, me = make_shop()
    theirs, _ = make_shop("Other shop", "other@example.com")
    client.force_login(me)
    assert client.get(path.format(mine.id)).status_code == 200
    assert client.get(path.format(theirs.id)).status_code == 404
    assert client.get(path.format(uuid.uuid4())).status_code == 404


def test_superusers_get_no_access_without_membership(make_shop):
    shop, _ = make_shop()
    with pytest.raises(Http404):
        get_shop(User.objects.create_superuser("root@example.com", "x"), shop.id)


def test_owner_only_refuses_staff(make_shop):
    shop, staff = make_shop(role=Membership.Role.STAFF)
    assert get_shop(staff, shop.id) == shop
    with pytest.raises(Http404):
        get_shop(staff, shop.id, owner_only=True)


def test_shops_with_the_same_name_do_not_share_a_folder(db):
    first, second = Shop.objects.create(name="Shop"), Shop.objects.create(name="Shop")
    assert first.key != second.key


def test_settings_refuse_to_start_without_a_secret_key():
    env = {k: v for k, v in os.environ.items() if not k.startswith("DUKAAN_")}
    code = subprocess.run([sys.executable, "-c", "import dukaan_web.settings"], cwd=settings.BASE_DIR, env=env,
                          capture_output=True, text=True, check=False)
    assert code.returncode != 0 and "DUKAAN_SECRET_KEY" in code.stderr


HOSTING = {"DUKAAN_SECRET_KEY": "k3y-" * 20, "DUKAAN_ALLOWED_HOSTS": "shop.example", "DUKAAN_EMAIL_HOST": "smtp.example",
           "DUKAAN_EMAIL_FROM": "dukaan@shop.example"}


def start(code, **env):
    clean = {k: v for k, v in os.environ.items() if not k.startswith("DUKAAN_")}
    return subprocess.run([sys.executable, "-c", f"from dukaan_web import settings as s; {code}"], cwd=settings.BASE_DIR,
                          env={**clean, **HOSTING, **env}, capture_output=True, text=True, check=False)


@pytest.mark.parametrize("missing", ["DUKAAN_EMAIL_HOST", "DUKAAN_EMAIL_FROM"])
def test_settings_refuse_to_start_without_email(missing):
    result = start("", **{missing: ""})
    assert result.returncode != 0 and result.stderr.strip().splitlines()[-1].count(missing)


def test_settings_from_the_environment():
    show = ("print(s.EMAIL_BACKEND.split('.')[-2], s.EMAIL_HOST, s.EMAIL_PORT, s.EMAIL_USE_TLS, s.EMAIL_USE_SSL, "
            "s.EMAIL_HOST_USER, s.EMAIL_HOST_PASSWORD, s.DEFAULT_FROM_EMAIL, hasattr(s, 'SECURE_PROXY_SSL_HEADER'), "
            "s.DATABASES['default'].get('USER'))")
    plain = start(show)
    assert plain.stdout.split() == ["smtp", "smtp.example", "587", "True", "False", "dukaan@shop.example", "False", "None"], (
        plain.stderr)
    full = start(show, DUKAAN_EMAIL_SECURITY="ssl", DUKAAN_EMAIL_USER="u", DUKAAN_EMAIL_PASSWORD="p", PGUSER="imports",
                 DUKAAN_TRUST_X_FORWARDED_PROTO="1", DUKAAN_WEB_DATABASE="web", DUKAAN_WEB_DATABASE_USER="web_user")
    assert full.stdout.split() == ["smtp", "smtp.example", "465", "False", "True", "u", "p", "dukaan@shop.example", "True",
                                   "web_user"], full.stderr


# ------------------------------------------------------------------ middleware
def test_request_size_limits(client, make_shop, settings, monkeypatch):
    shop, user = make_shop()
    client.force_login(user)
    monkeypatch.setattr("django.http.request.HttpRequest._load_post_and_files", lambda self: pytest.fail("read the body"))

    def send(path, length):
        return client.post(path, b"a=b", content_type="application/x-www-form-urlencoded", CONTENT_LENGTH=str(length))
    upload, big = f"/shops/{shop.id}/uploads/new/", settings.MAX_FORM_BYTES + 1
    for path in ("/", "/shops/new/", "/nothing/", f"/shops/{shop.id}/uploads/", f"/shops/new/?{upload}", f"/x{upload}"):
        assert send(path, big).status_code == 413, path
    page = send(upload, settings.MAX_UPLOAD_BYTES * 2)
    assert page.status_code == 413 and "<form" in page.content.decode()  # its own page, with the form to try again
    for wrong in ("-1", "x", "9" * 5000):
        assert send(upload, wrong).status_code == 400


def test_form_limit_leaves_room(client, make_shop, settings):
    client.force_login(make_shop()[1])
    assert client.post("/shops/new/", {"name": "x" * (settings.MAX_FORM_BYTES - 1000)}).status_code == 200


def test_nothing_private_is_stored_by_the_browser(client, make_shop):
    shop, user = make_shop()
    assert "no-store" not in client.get("/").get("Cache-Control", "")
    client.force_login(user)
    for path in ("/", "/nothing/", f"/shops/{shop.id}/", f"/shops/{shop.id}/uploads/"):
        assert {"private", "no-store"} <= set(client.get(path)["Cache-Control"].split(", ")), path


def test_content_policy_is_ours_or_the_dashboards(client, make_shop):
    shop, user = make_shop()
    (shop.site / "data").mkdir(parents=True)
    (shop.site / "data" / "meta.json").write_text("{}")
    client.force_login(user)
    ours = client.get("/shops/")["Content-Security-Policy"]
    assert ours == ("default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; "
                    "base-uri 'none'")
    dashboard = client.get(f"/shops/{shop.id}/dashboard/")
    assert "connect-src" in dashboard["Content-Security-Policy"] and dashboard["Cache-Control"] == "private, no-store"


def test_language_switch(client, db):
    response = client.post("/i18n/setlang/", {"language": "so", "next": "/"}, follow=True)
    assert 'lang="so"' in response.content.decode()
