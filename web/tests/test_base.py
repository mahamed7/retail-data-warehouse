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


def test_language_switch(client, db):
    response = client.post("/i18n/setlang/", {"language": "so", "next": "/"}, follow=True)
    assert 'lang="so"' in response.content.decode()
