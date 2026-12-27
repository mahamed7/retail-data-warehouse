import re
from datetime import timedelta

import pytest
from accounts import throttle
from accounts.devices import COOKIE
from accounts.models import Attempt, User
from django.core import mail, signing
from django.test import Client, RequestFactory
from django.utils import timezone

PHRASE = "a-long-test-phrase"
NEW = "another-long-phrase"


@pytest.fixture
def person(db):
    return User.objects.create_user("owner@example.com", PHRASE)


def link_in(message):
    return re.search(r"http://testserver(/\S+)", message.body).group(1)


def sign_in(client, email="owner@example.com", password=PHRASE, **extra):
    return client.post("/account/login/", {"username": email, "password": password}, **extra)


def signed_in(client):
    return "_auth_user_id" in client.session


def test_sign_up_from_email_to_account(client, db):
    response = client.post("/account/signup/", {"email": "New@Example.com"})
    assert response.url == "/account/signup/sent/" and client.get(response.url).status_code == 200
    assert not User.objects.exists()  # nothing until the address is proved
    link = link_in(mail.outbox[0])
    assert client.get(link).status_code == 200 and not User.objects.exists()
    response = client.post(link, {"new_password1": NEW, "new_password2": NEW})
    assert response.url == "/shops/" and signed_in(client)
    assert User.objects.get().email == "new@example.com" and User.objects.get().check_password(NEW)

    again = Client()
    assert again.post(link, {"new_password1": PHRASE, "new_password2": PHRASE}).url == "/account/login/"
    assert User.objects.get().check_password(NEW) and not signed_in(again)


def test_sign_up_checks_the_password(client, db):
    client.post("/account/signup/", {"email": "hodan.market@example.com"})
    link = link_in(mail.outbox[0])
    for bad in ("12345678901", "short", "password123", "hodan.market@example"):
        assert client.post(link, {"new_password1": bad, "new_password2": bad}).status_code == 200
    assert not User.objects.exists()


def test_sign_up_links_cannot_be_made_up_or_kept(client, db, settings):
    assert client.get("/account/signup/made-up/").status_code == 404
    assert client.get(f"/account/signup/{signing.dumps('a@example.com', salt='other')}/").status_code == 404
    client.post("/account/signup/", {"email": "a@example.com"})
    settings.PASSWORD_RESET_TIMEOUT = -1
    assert client.get(link_in(mail.outbox[0])).status_code == 404


@pytest.mark.parametrize("path", ["/account/signup/", "/account/password/reset/"])
def test_pages_do_not_tell_who_has_an_account(person, path):
    seen = []
    for email in (person.email, "nobody@example.com"):
        client = Client()
        response = client.post(path, {"email": email})
        seen.append((response.status_code, response.url, client.get(response.url).content))
        assert mail.outbox[-1].to == [email]
    assert seen[0][:2] == seen[1][:2]
    assert len(mail.outbox) == 2  # one each, so the time taken is alike too
    assert re.sub(rb'value="\w{64}"', b"", seen[0][2]) == re.sub(rb'value="\w{64}"', b"", seen[1][2])
    assert User.objects.count() == 1


def test_a_failing_mail_server_shows_nothing(client, person, settings):
    settings.EMAIL_BACKEND = "no.such.Backend"
    for email in (person.email, "nobody@example.com"):
        assert client.post("/account/password/reset/", {"email": email}).status_code == 302


def test_wrong_password_and_unknown_email_look_the_same(client, person):
    User.objects.create_user("closed@example.com", PHRASE, is_active=False)
    errors = [sign_in(client, *who).context["form"].non_field_errors() for who in (
        (person.email, "wrong"), ("nobody@example.com", "wrong"), ("closed@example.com", PHRASE))]
    assert errors[0] == errors[1] == errors[2] and errors[0]


def test_sign_in_and_out(client, person):
    assert sign_in(client, " OWNER@example.com ").url == "/shops/" and signed_in(client)
    assert client.get("/account/logout/").status_code == 405 and signed_in(client)
    client.post("/account/logout/")
    assert not signed_in(client)


def test_sign_in_does_not_send_people_to_other_sites(client, person):
    data = {"username": person.email, "password": PHRASE, "next": "https://bad.example/"}
    assert client.post("/account/login/", data).url == "/shops/"


def test_password_reset(client, person):
    client.force_login(person)
    other = Client()
    other.post("/account/password/reset/", {"email": person.email})
    link = link_in(mail.outbox[0])
    form = other.get(link).url
    assert other.post(form, {"new_password1": NEW, "new_password2": NEW}).url == "/account/login/"
    assert client.get("/shops/").status_code == 302  # signed out everywhere
    assert b"no longer works" in Client().get(link).content
    assert sign_in(other, password=PHRASE).status_code == 200 and sign_in(other, password=NEW).status_code == 302


def test_change_password(client, person):
    assert client.get("/account/password/").url.startswith("/account/login/")
    other = Client()
    client.force_login(person)
    other.force_login(person)
    wrong = {"old_password": "wrong", "new_password1": NEW, "new_password2": NEW}
    assert client.post("/account/password/", wrong).status_code == 200
    assert client.post("/account/password/", {**wrong, "old_password": PHRASE}).url == "/shops/"
    assert client.get("/shops/").status_code == 200 and other.get("/shops/").status_code == 302


@pytest.mark.parametrize("path", ["signup/", "login/", "logout/", "password/", "password/reset/"])
def test_account_forms_need_the_csrf_token(person, path):
    client = Client(enforce_csrf_checks=True)
    client.force_login(person)
    assert client.post(f"/account/{path}", {}).status_code == 403


@pytest.mark.parametrize("email", ["owner@example.com", "nobody@example.com"])
def test_too_many_tries_for_one_email(client, person, email):
    for number in range(5):
        response = sign_in(client, email.upper() if number % 2 else email, "wrong", REMOTE_ADDR=f"10.0.0.{number}")
        assert response.context["form"].has_error("__all__", "invalid_login")
    response = sign_in(client, email, REMOTE_ADDR="10.0.0.99")  # even the right password waits
    assert response.context["form"].has_error("__all__", "too_many")
    Attempt.objects.update(created_at=timezone.now() - timedelta(minutes=16))
    assert not sign_in(client, email, "wrong").context["form"].has_error("__all__", "too_many")


def test_too_many_tries_from_one_address(client, person, monkeypatch):
    monkeypatch.setitem(throttle.LIMITS, Attempt.Kind.SIGN_IN, throttle.Limit(timedelta(minutes=15), 5, 3))
    for number in range(3):
        sign_in(client, f"{number}@example.com", "wrong", HTTP_X_FORWARDED_FOR=f"10.0.0.{number}")
    assert sign_in(client, HTTP_X_FORWARDED_FOR="10.0.0.9").context["form"].has_error("__all__", "too_many")
    assert sign_in(client, REMOTE_ADDR="10.9.9.9").status_code == 302


def test_success_and_reset_clear_the_count(client, person):
    for _ in range(4):
        sign_in(client, password="wrong")
    assert sign_in(client).status_code == 302 and not Attempt.objects.exists()
    for _ in range(6):
        sign_in(client, password="wrong")
    client.post("/account/password/reset/", {"email": person.email})
    client.post(client.get(link_in(mail.outbox[0])).url, {"new_password1": NEW, "new_password2": NEW})
    assert sign_in(client, password=NEW).status_code == 302


def test_nobody_can_be_flooded_with_email(client, person):
    for _ in range(7):
        for path in ("/account/password/reset/", "/account/signup/"):
            assert client.post(path, {"email": person.email}).status_code == 302
    assert len(mail.outbox) == 10  # 5 of each: sign-up emails must not use up the way back in


# --- known devices ----------------------------------------------------------------------


def lock(email, times=6):
    attacker = Client(REMOTE_ADDR="10.6.6.6")
    for _ in range(times):
        response = sign_in(attacker, email, "wrong")
    return response


def code(response):
    return response.context["form"].non_field_errors().as_data()[0].code


def carry_cookie(client):
    """A new visit with only the device cookie."""
    other = Client()
    other.cookies[COOKIE] = client.cookies[COOKIE].value
    return other


def test_a_known_device_is_not_locked_by_others(client, person):
    sign_in(client)
    client.post("/account/logout/")
    assert code(lock(person.email)) == "too_many"
    assert code(sign_in(Client())) == "too_many"
    assert code(sign_in(client, password="wrong")) == "invalid_login"  # it does not replace the password
    assert sign_in(client, " OWNER@example.com").status_code == 302
    assert code(sign_in(Client())) == "too_many"  # and gives the attacker no new tries


def test_a_known_device_has_its_own_limit(client, person):
    sign_in(client)
    client.post("/account/logout/")
    for _ in range(5):
        assert code(sign_in(client, password="wrong")) == "invalid_login"
    assert code(sign_in(client)) == "too_many"
    assert sign_in(Client()).status_code == 302


def test_the_device_cookie_is_for_one_account_only(client, person):
    other = User.objects.create_user("other@example.com", PHRASE)
    sign_in(client)
    device = carry_cookie(client)
    lock(other.email)
    lock("nobody@example.com")
    for email in (other.email, "nobody@example.com"):
        assert code(sign_in(device, email)) == "too_many"
    assert not signed_in(device) and device.get("/shops/").status_code == 302


def test_people_sharing_a_computer_are_all_remembered(client, person):
    other = User.objects.create_user("other@example.com", PHRASE)
    for email in (person.email, other.email, person.email):
        sign_in(client, email)
        client.post("/account/logout/")
    assert len(client.cookies[COOKIE].value.split(".")) == 2
    for email in (person.email, other.email):
        lock(email)
        assert sign_in(client, email).status_code == 302


def test_the_device_cookie_ends_with_the_password(client, person):
    sign_in(client)
    old = carry_cookie(client)
    client.post("/account/password/", {"old_password": PHRASE, "new_password1": NEW, "new_password2": NEW})
    lock(person.email)
    assert code(sign_in(old, password=NEW)) == "too_many"
    client.post("/account/logout/")
    assert sign_in(client, password=NEW).status_code == 302  # the browser that changed it is still known


@pytest.mark.parametrize("value", ["", "x", "a-b", "é" * 22, "A" * 22 + "-" + "0" * 64, ("A" * 22 + "-" + "0" * 64 + ".") * 50])
def test_a_made_up_device_cookie_is_ignored(person, value):
    lock(person.email)
    client = Client()
    client.cookies[COOKIE] = value
    assert code(sign_in(client)) == "too_many"


@pytest.mark.parametrize("secure", [True, False])
def test_device_cookie_settings(client, person, settings, secure):
    settings.SESSION_COOKIE_SECURE = secure
    cookie = sign_in(client).cookies[COOKIE]
    assert cookie["httponly"] and cookie["samesite"] == "Lax" and bool(cookie["secure"]) is secure
    assert cookie["path"] == "/account/" and person.email not in cookie.value
    assert COOKIE not in sign_in(Client(), password="wrong").cookies


def test_signing_up_makes_the_device_known(client, db):
    client.post("/account/signup/", {"email": "new@example.com"})
    client.post(link_in(mail.outbox[0]), {"new_password1": NEW, "new_password2": NEW})
    client.post("/account/logout/")
    lock("new@example.com")
    assert sign_in(client, "new@example.com", NEW).status_code == 302


def test_attempts_keep_no_email_and_group_ipv6(db):
    request = RequestFactory().get("/", REMOTE_ADDR="2001:db8::1")
    row = throttle.attempt(request, Attempt.Kind.SIGN_IN, "owner@example.com")
    assert "owner" not in row.email_key and row.address == "2001:db8::/64"
    request.META["REMOTE_ADDR"] = "::ffff:10.0.0.1"
    assert throttle.network(request) == "10.0.0.1"
    request.META["REMOTE_ADDR"] = ""
    assert throttle.network(request) == ""
