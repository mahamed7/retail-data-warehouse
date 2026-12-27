import os
import re
import subprocess
import sys
import uuid

import pytest
from accounts.models import User
from django.conf import settings as project
from django.test import Client
from django.urls import get_resolver
from shops import people
from shops.dashboard import FILES
from shops.models import Invitation, Membership, Shop

OWNER, STAFF = Membership.Role.OWNER, Membership.Role.STAFF


@pytest.fixture
def site(make_shop):
    """A shop with made-up figures, and the page and code left there by an old import."""
    shop, owner = make_shop()
    for name in FILES:
        path = shop.site / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{name} of {shop.id}", encoding="utf-8")
    (shop.folder / "secret.csv").write_text("secret", encoding="utf-8")
    (shop.site / "data" / "extra.json").write_text("secret", encoding="utf-8")
    return shop, owner


def join(shop, email, role=STAFF):
    user = User.objects.filter(email=email).first() or User.objects.create_user(email, "a-long-test-phrase")
    return Membership.objects.create(user=user, shop=shop, role=role)


def shop_urls(shop, member, invitation):
    """(address, is it a change, is it for owners only) for every address that takes a shop id."""
    base = f"/shops/{shop.id}/"
    return [
        (base, False, False),
        (base + "dashboard/", False, False),
        *((f"{base}dashboard/{name}", False, False) for name in FILES),
        (base + "edit/", False, True),
        (base + "people/", False, True),
        (f"{base}people/{member.id}/role/", True, True),
        (f"{base}people/{member.id}/remove/", True, True),
        (f"{base}people/invitations/{invitation.id}/cancel/", True, True),
    ]


@pytest.fixture
def everything(site):
    shop, owner = site
    member = join(shop, "staff@example.com")
    invitation = Invitation.objects.create(shop=shop, email="friend@example.com", invited_by=owner)
    return shop, owner, member, invitation


def test_the_url_list_above_is_complete(everything):
    shop, _, member, invitation = everything
    routes = [str(p.pattern) for r in get_resolver().url_patterns if str(r.pattern) == "shops/"
              for p in r.url_patterns if "shop_id" in str(p.pattern)]
    assert len(routes) == len(shop_urls(shop, member, invitation))


def test_other_people_get_404_everywhere_and_change_nothing(everything, make_shop, client):
    shop, _, member, invitation = everything
    _, stranger = make_shop("Other shop", "other@example.com")
    client.force_login(stranger)
    for url, change, _ in shop_urls(shop, member, invitation):
        assert client.post(url, {"role": OWNER, "name": "x", "email": "x@example.com"}).status_code in (404, 405), url
        assert client.get(url).status_code == (405 if change else 404), url
    shop.refresh_from_db()
    member.refresh_from_db()
    assert shop.name == "Hodan Mini Market" and member.role == STAFF
    assert shop.memberships.count() == 2 and list(shop.invitations.all()) == [invitation]


def test_visitors_are_sent_to_sign_in(everything, client):
    shop, _, member, invitation = everything
    for url, _, _ in shop_urls(shop, member, invitation):
        assert client.get(url).url.startswith("/account/login/"), url


def test_staff_see_the_shop_but_manage_nothing(everything, client):
    shop, _, member, invitation = everything
    client.force_login(member.user)
    for url, change, owners in shop_urls(shop, member, invitation):
        response = client.post(url, {"role": OWNER, "name": "x"}) if change else client.get(url)
        assert response.status_code == (404 if owners else 200), url
    assert client.post(f"/shops/{shop.id}/edit/", {"name": "x"}).status_code == 404
    assert client.post(f"/shops/{shop.id}/people/", {"email": "x@example.com", "role": OWNER}).status_code == 404
    assert b"/people/" not in client.get(f"/shops/{shop.id}/").content
    member.refresh_from_db()
    assert member.role == STAFF


def test_an_owner_cannot_reach_another_shop_through_their_own(everything, make_shop, client):
    shop, _, member, invitation = everything
    mine, me = make_shop("Other shop", "other@example.com")
    client.force_login(me)
    for path in (f"people/{member.id}/role/", f"people/{member.id}/remove/",
                 f"people/invitations/{invitation.id}/cancel/", f"people/{10**30}/remove/"):
        assert client.post(f"/shops/{mine.id}/{path}", {"role": OWNER}).status_code == 404
    assert shop.memberships.count() == 2 and shop.invitations.count() == 1


def test_changes_need_post_and_the_csrf_token(everything):
    shop, owner, member, invitation = everything
    client = Client(enforce_csrf_checks=True)
    client.force_login(owner)
    changes = [url for url, change, _ in shop_urls(shop, member, invitation) if change] + [
        "/shops/invitations/1/accept/", "/shops/invitations/1/decline/"]
    for url in changes:
        assert client.get(url).status_code == 405, url
    for url in [*changes, "/shops/new/", f"/shops/{shop.id}/edit/", f"/shops/{shop.id}/people/"]:
        assert client.post(url, {"role": OWNER, "name": "x"}).status_code == 403, url


def test_create_a_shop(client, db):
    user = User.objects.create_user("new@example.com", "a-long-test-phrase")
    client.force_login(user)
    assert client.get("/shops/new/").status_code == 200
    response = client.post("/shops/new/", {"name": "Hodan", "currency": "SLSH"})
    shop = Shop.objects.get()
    assert response.url == f"/shops/{shop.id}/" and shop.currency == "SLSH"
    assert shop.memberships.get().user == user and shop.memberships.get().role == OWNER
    page = client.get(response.url).content.decode()
    assert "Upload your first file" in page and f"/shops/{shop.id}/uploads/" in page and "/dashboard/" not in page
    for bad in ({"name": "", "currency": "USD"}, {"name": "x", "currency": "usd; drop"}, {"name": "--id=x", "currency": "USD"}):
        assert client.post("/shops/new/", bad).status_code == 200
    assert Shop.objects.count() == 1


def test_a_shop_is_never_left_without_its_owner(client, db, monkeypatch):
    client.force_login(User.objects.create_user("new@example.com", "a-long-test-phrase"))

    def fail(**_):
        raise RuntimeError
    monkeypatch.setattr(Membership.objects, "create", fail)
    with pytest.raises(RuntimeError):
        client.post("/shops/new/", {"name": "Hodan", "currency": "USD"})
    assert not Shop.objects.exists()


def test_shops_per_person_are_limited(client, make_shop, settings):
    settings.MAX_SHOPS_PER_PERSON = 3
    _, user = make_shop()
    make_shop("Where I am staff", role=STAFF)  # does not count
    client.force_login(user)

    def create():
        return client.post("/shops/new/", {"name": "New", "currency": "USD"})
    assert [create().status_code for _ in range(4)] == [302, 302, 200, 200]
    assert "already have 3 shops" in create().content.decode()

    # Handing a shop over makes no room, or two accounts could make shops without end.
    given = Shop.objects.filter(created_by=user).first()
    friend = join(given, "friend@example.com", OWNER)
    people.remove(friend.user, given.id, given.memberships.get(user=user).id)
    assert create().status_code == 200 and Shop.objects.filter(created_by=user).count() == 2


def test_becoming_owner_is_never_refused(make_shop, settings):
    settings.MAX_SHOPS_PER_PERSON = 1
    shop, owner = make_shop()
    _, friend = make_shop("Their own", "friend@example.com")
    people.invite(owner, shop.id, friend.email, OWNER)
    people.answer_invitation(friend, shop.invitations.get().id, accept=True)
    assert shop.memberships.get(user=friend).role == OWNER


def test_owner_edits_the_name_only(client, make_shop):
    shop, owner = make_shop()
    client.force_login(owner)
    assert client.post(f"/shops/{shop.id}/edit/", {"name": "New name", "currency": "ETB"}).status_code == 302
    shop.refresh_from_db()
    assert (shop.name, shop.currency) == ("New name", "USD")


def test_inviting_says_the_same_with_or_without_an_account(client, make_shop):
    shop, owner = make_shop()
    User.objects.create_user("has@example.com", "a-long-test-phrase")
    client.force_login(owner)
    pages = []
    for email in ("has@example.com", "not@example.com"):
        page = client.post(f"/shops/{shop.id}/people/", {"email": email, "role": STAFF}, follow=True).content.decode()
        client.post(f"/shops/{shop.id}/people/invitations/{shop.invitations.get().id}/cancel/")
        client.get(f"/shops/{shop.id}/people/")  # shows, and so clears, the last message
        pages.append(re.sub(r'value="\w{64}"|invitations/\d+', "", page.replace(email, "")))
    assert pages[0] == pages[1]
    assert shop.memberships.count() == 1


def test_an_invitation_is_accepted_by_the_person_invited(client, make_shop):
    shop, owner = make_shop()
    client.force_login(owner)
    client.post(f"/shops/{shop.id}/people/", {"email": "Friend@example.com", "role": STAFF})
    client.post(f"/shops/{shop.id}/people/", {"email": "friend@example.com", "role": OWNER})  # changed their mind
    invitation = shop.invitations.get()

    _, stranger = make_shop("Other shop", "other@example.com")
    client.force_login(stranger)
    assert b"Hodan Mini Market" not in client.get("/shops/").content
    for answer in ("accept", "decline"):
        assert client.post(f"/shops/invitations/{invitation.id}/{answer}/").status_code == 404

    friend = User.objects.create_user("friend@example.com", "a-long-test-phrase")
    client.force_login(friend)
    assert client.get(f"/shops/{shop.id}/").status_code == 404  # not before saying yes
    assert b"Hodan Mini Market" in client.get("/shops/").content
    assert client.post(f"/shops/invitations/{invitation.id}/accept/").url == f"/shops/{shop.id}/"
    assert shop.memberships.get(user=friend).role == OWNER and not shop.invitations.exists()


def test_declined_and_repeated_invitations(client, make_shop):
    shop, owner = make_shop()
    friend = User.objects.create_user("friend@example.com", "a-long-test-phrase")
    people.invite(owner, shop.id, friend.email, STAFF)
    client.force_login(friend)
    client.post(f"/shops/invitations/{shop.invitations.get().id}/decline/")
    assert not shop.invitations.exists() and shop.memberships.count() == 1
    client.force_login(owner)
    page = client.post(f"/shops/{shop.id}/people/", {"email": owner.email, "role": STAFF})
    assert b"already in the shop" in page.content and not shop.invitations.exists()


def test_roles_and_removal(client, everything):
    shop, owner, member, _ = everything
    client.force_login(owner)
    people_url = f"/shops/{shop.id}/people/"
    client.post(f"{people_url}{member.id}/role/", {"role": "king"})
    member.refresh_from_db()
    assert member.role == STAFF
    client.post(f"{people_url}{member.id}/role/", {"role": OWNER})
    member.refresh_from_db()
    assert member.role == OWNER
    client.post(f"{people_url}{member.id}/remove/")
    assert not Membership.objects.filter(pk=member.pk).exists()
    client.force_login(member.user)
    assert client.get(f"/shops/{shop.id}/dashboard/").status_code == 404


def test_the_last_owner_stays(client, everything):
    shop, owner, member, _ = everything
    mine = shop.memberships.get(user=owner)
    client.force_login(owner)
    for path, data in (("role", {"role": STAFF}), ("remove", {})):
        page = client.post(f"/shops/{shop.id}/people/{mine.id}/{path}/", data, follow=True)
        assert b"needs at least one owner" in page.content
    mine.refresh_from_db()
    assert mine.role == OWNER
    people.change_role(owner, shop.id, member.id, OWNER)
    assert client.post(f"/shops/{shop.id}/people/{mine.id}/role/", {"role": STAFF}).url == f"/shops/{shop.id}/"
    assert client.get(f"/shops/{shop.id}/people/").status_code == 404


def test_a_removed_owner_leaves_no_invitations_behind(make_shop):
    shop, owner = make_shop()
    second = join(shop, "second@example.com", OWNER)
    people.invite(second.user, shop.id, "their-other-address@example.com", OWNER)
    people.invite(owner, shop.id, "friend@example.com", STAFF)
    people.remove(owner, shop.id, second.id)
    assert [i.email for i in shop.invitations.all()] == ["friend@example.com"]


RACE = """
import sys, threading
from dukaan_web import settings
settings.DATABASES["default"]["NAME"] = sys.argv[1]
import django
django.setup()
from django.core.management import call_command
from django.db import connection
from django.http import Http404
call_command("migrate", verbosity=0)
from accounts.models import User
from shops import people
from shops.models import Membership, Shop

def together(*jobs):
    gate = threading.Barrier(len(jobs))
    def run(job):
        gate.wait()
        try:
            job()
        except (people.LastOwner, people.TooManyShops, Http404):
            pass
        finally:
            connection.close()
    threads = [threading.Thread(target=run, args=(job,)) for job in jobs]
    [t.start() for t in threads]
    [t.join() for t in threads]

a, b = (User.objects.create(email=f"{n}@example.com") for n in "ab")
for number in range(10):
    shop = Shop.objects.create(name="Shop")
    ma, mb = (Membership.objects.create(user=u, shop=shop, role="owner") for u in (a, b))
    if number % 2:
        together(lambda: people.remove(a, shop.id, ma.id), lambda: people.remove(b, shop.id, mb.id))
    else:
        together(lambda: people.change_role(a, shop.id, mb.id, "staff"), lambda: people.remove(b, shop.id, ma.id))
    print(shop.memberships.filter(role="owner").count())

c = User.objects.create(email="c@example.com")
for _ in range(3):
    together(*[lambda: people.create_shop(c, Shop(name="Shop"))] * 4)
print("shops", Shop.objects.filter(created_by=c).count(), Membership.objects.filter(user=c).count())
"""


@pytest.mark.parametrize("engine", ["sqlite", "postgresql"])
def test_two_owners_leaving_at_the_same_moment(tmp_path, engine):
    """And one person making many shops at once. With the real settings, since the tests' own database is in memory.

    PostgreSQL runs only where DUKAAN_RACE_DATABASE names an empty database, as in CI.
    """
    postgres = os.environ.get("DUKAAN_RACE_DATABASE")
    if engine == "postgresql" and not postgres:
        pytest.skip("set DUKAAN_RACE_DATABASE to an empty PostgreSQL database")
    env = {**os.environ, "DUKAAN_DEBUG": "1", "DJANGO_SETTINGS_MODULE": "dukaan_web.settings"}
    env.pop("DUKAAN_WEB_DATABASE", None)
    name = str(tmp_path / "race.sqlite3")
    if engine == "postgresql":
        name = env["DUKAAN_WEB_DATABASE"] = postgres
    run = subprocess.run([sys.executable, "-c", RACE, name], cwd=project.BASE_DIR, env=env,
                         capture_output=True, text=True, check=False)
    assert run.stdout.split() == ["1"] * 10 + ["shops", "5", "5"], run.stderr


def test_dashboard_files(client, site):
    shop, owner = site
    client.force_login(owner)
    assert f"/shops/{shop.id}/dashboard/".encode() in client.get(f"/shops/{shop.id}/").content
    for name, content_type in {"": FILES["index.html"], **FILES}.items():
        response = client.get(f"/shops/{shop.id}/dashboard/{name}")
        if name.startswith("data/"):
            assert response.content.decode() == f"{name} of {shop.id}"
        else:  # ours, not the copy in the shop's folder
            assert response.content == (project.REPO / "dashboard" / (name or "index.html")).read_bytes()
        assert response["Content-Type"] == content_type
        assert response["Cache-Control"] == "private, no-store"
        assert response["X-Content-Type-Options"] == "nosniff"
        assert client.post(f"/shops/{shop.id}/dashboard/{name}").status_code == 405


def test_dashboard_policy(client, site):
    shop, owner = site
    client.force_login(owner)
    policy = client.get(f"/shops/{shop.id}/dashboard/")["Content-Security-Policy"]
    here = f"http://testserver/shops/{shop.id}/dashboard/"
    assert "default-src 'none'" in policy and f"connect-src {here}data/;" in policy and "unsafe" not in policy
    page = (project.REPO / "dashboard" / "index.html").read_text(encoding="utf-8")
    assert policy.count("'sha256-") == len(re.findall(r"<script>", page)) == 1
    # Everything the page loads is allowed, so a change to dashboard/index.html is noticed here.
    for source in re.findall(r'<script[^>]* src="([^"]+)"', page) + re.findall(r'rel="stylesheet" href="([^"?]+)', page):
        assert (source if source.startswith("https:") else here + source) in policy, source


@pytest.mark.parametrize("path", [
    "../secret.csv", "%2e%2e/secret.csv", "..%2fsecret.csv", "..%5csecret.csv", "data/../../secret.csv",
    "data/extra.json", "data/", "data/meta.json/", "data/meta.json%00", "data%5cmeta.json", "//etc/passwd",
    "C:/Windows/win.ini", "APP.JS", "app.js.", "app.js::$DATA", "secret.csv"])
def test_only_listed_files_are_served(client, site, path):
    shop, owner = site
    client.force_login(owner)
    response = client.get(f"/shops/{shop.id}/dashboard/{path}")
    assert response.status_code == 404 and b"secret" not in response.content.replace(b"secret.csv", b"")


def test_no_dashboard_yet(client, make_shop):
    shop, owner = make_shop()
    client.force_login(owner)
    for name in ("", *FILES):
        assert client.get(f"/shops/{shop.id}/dashboard/{name}").status_code == 404
    (shop.site / "data").mkdir(parents=True)
    (shop.site / "index.html").write_text("x", encoding="utf-8")
    assert client.get(f"/shops/{shop.id}/dashboard/").status_code == 404
    (shop.site / "data" / "meta.json").write_text("{}", encoding="utf-8")
    assert client.get(f"/shops/{shop.id}/dashboard/").status_code == 200
    assert client.get(f"/shops/{shop.id}/dashboard/data/summary.json").status_code == 404


def test_unknown_shop(client, make_shop):
    client.force_login(make_shop()[1])
    assert client.get(f"/shops/{uuid.uuid4()}/dashboard/").status_code == 404
