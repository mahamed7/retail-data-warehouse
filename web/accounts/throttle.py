"""Slows down password guessing and email flooding, per email address and per network address.

It does not stop everything:
* someone can block another person's sign-in for a while by failing on purpose (a password reset clears it);
* guessing one common password across many emails from many networks stays under both limits;
* people behind one shared network address share its limit, so that one is set high.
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
    per_email: int
    per_address: int


LIMITS = {
    Attempt.Kind.SIGN_IN: Limit(timedelta(minutes=15), 5, 50),
    Attempt.Kind.EMAIL: Limit(timedelta(hours=1), 5, 50),
}
LONGEST = max(limit.window for limit in LIMITS.values())


def email_key(email: str) -> str:
    """A fingerprint, because people sometimes type their password in the email box."""
    return salted_hmac("accounts.throttle", email.strip().lower()).hexdigest()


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
    """Record a try, or return None when there have been too many.

    Recorded before the password is checked, so tries sent at the same moment count too.
    """
    now, limit = timezone.now(), LIMITS[kind]
    Attempt.objects.filter(created_at__lt=now - LONGEST).delete()
    mine = Attempt.objects.create(kind=kind, email_key=email_key(email), address=network(request))
    recent = Attempt.objects.filter(kind=kind, created_at__gte=now - limit.window)
    too_many = recent.filter(email_key=mine.email_key).count() > limit.per_email or (
        mine.address and recent.filter(address=mine.address).count() > limit.per_address)
    if too_many:
        mine.delete()  # only real tries count, so waiting always helps
        return None
    return mine


def clear_sign_ins(email: str) -> None:
    Attempt.objects.filter(kind=Attempt.Kind.SIGN_IN, email_key=email_key(email)).delete()
