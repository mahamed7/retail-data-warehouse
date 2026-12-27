"""Slows down password guessing and email flooding, per email address and per network address.

A browser that has signed in before has an allowance of its own (devices.py), so failing on purpose does
not lock people out of their usual phone or computer. What is still possible:
* someone who knows an email can keep a *new* device from signing in with it, 15 minutes at a time. The
  way in is then a new password by email: that clears the count, and has its own allowance;
* asking for someone's password reset 5 times in an hour stops a sixth email, but the 5 did arrive and work;
* guessing one common password across many emails from many networks stays under both limits;
* people behind one shared network address share its limits, so those are set high. Someone among them can
  use them up: then the others cannot sign in on a new device or get emails for a while.
The network address is the direct connection's. X-Forwarded-For is ignored, since anyone can write it, so
behind a proxy the hosting must set REMOTE_ADDR itself or all visitors will share one address.
"""

import ipaddress
from datetime import timedelta
from typing import NamedTuple

from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import Attempt


class Limit(NamedTuple):
    window: timedelta
    per_key: int
    per_address: int = 0


LIMITS = {
    Attempt.Kind.SIGN_IN: Limit(timedelta(minutes=15), 5, 50),
    Attempt.Kind.DEVICE: Limit(timedelta(minutes=15), 5),
    Attempt.Kind.SIGN_UP: Limit(timedelta(hours=1), 5, 50),
    Attempt.Kind.RESET: Limit(timedelta(hours=1), 5, 50),
}
LONGEST = max(limit.window for limit in LIMITS.values())


def fingerprint(text: str) -> str:
    """Not the text itself, because people sometimes type their password in the email box."""
    return salted_hmac("accounts.throttle", text.strip().lower()).hexdigest()


def network(request) -> str:
    try:
        address = ipaddress.ip_address(request.META.get("REMOTE_ADDR", ""))
    except ValueError:
        return ""
    address = getattr(address, "ipv4_mapped", None) or address
    if address.version == 6:  # one customer usually holds a whole /64
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


def attempt(request, kind, email: str) -> Attempt | None:
    """Record a try, or return None when there have been too many."""
    return _record(kind, email, network(request))


def attempt_on_device(device: str) -> Attempt | None:
    """A sign-in on a known device: only its own failures count, whatever happens elsewhere."""
    return _record(Attempt.Kind.DEVICE, device, "")


def _record(kind, text: str, address: str) -> Attempt | None:
    # Recorded before the password is checked, so tries sent at the same moment count too.
    now, limit = timezone.now(), LIMITS[kind]
    Attempt.objects.filter(created_at__lt=now - LONGEST).delete()
    mine = Attempt.objects.create(kind=kind, email_key=fingerprint(text), address=address)
    recent = Attempt.objects.filter(kind=kind, created_at__gte=now - limit.window)
    if recent.filter(email_key=mine.email_key).count() > limit.per_key or (
            address and recent.filter(address=address).count() > limit.per_address):
        mine.delete()  # only real tries count, so waiting always helps
        return None
    return mine


def clear_sign_ins(email: str) -> None:
    Attempt.objects.filter(kind=Attempt.Kind.SIGN_IN, email_key=fingerprint(email)).delete()


def clear_device(device: str) -> None:
    Attempt.objects.filter(kind=Attempt.Kind.DEVICE, email_key=fingerprint(device)).delete()
