"""Remembers that a person has signed in with this browser, for one purpose: throttle.py then counts its
failed sign-ins apart from everyone else's. The password is still needed, and the messages are the same.

The cookie holds random device numbers, each with a signature over the number, the account and its password
hash. So it says nothing by itself, works for that account only, and ends when the password changes. Shops
share computers, so it has room for a few people.
"""

import re

from django.conf import settings
from django.urls import reverse
from django.utils.crypto import constant_time_compare, get_random_string, salted_hmac

from .models import User

COOKIE = "dukaan_device"
PEOPLE = 5
MAX_AGE = 180 * 24 * 60 * 60


def _signature(device: str, user: User) -> str:
    return salted_hmac("accounts.devices", f"{device}:{user.pk}:{user.password}", algorithm="sha256").hexdigest()


def _entries(request) -> list[tuple[str, str]]:
    return re.findall(r"([A-Za-z0-9]{22})-([0-9a-f]{64})", request.COOKIES.get(COOKIE, ""))[:PEOPLE]


def _device_of(request, user: User) -> str | None:
    for device, signature in _entries(request):
        if constant_time_compare(signature, _signature(device, user)):
            return device
    return None


def known_device(request, email: str) -> str | None:
    """This browser's number, if the owner of this email has signed in with it."""
    if not _entries(request):
        return None
    user = User.objects.filter(email=email.strip().lower(), is_active=True).first()
    return _device_of(request, user) if user else None


def remember(request, response, user: User) -> None:
    device = _device_of(request, user) or get_random_string(22)
    others = [entry for entry in _entries(request) if entry[0] != device]
    entries = [(device, _signature(device, user)), *others][:PEOPLE]
    response.set_cookie(COOKIE, ".".join("-".join(entry) for entry in entries), max_age=MAX_AGE,
                        path=reverse("accounts:login").removesuffix("login/"), httponly=True, samesite="Lax",
                        secure=settings.SESSION_COOKIE_SECURE)
