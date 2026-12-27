import logging

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)


def send(name: str, to: str, context: dict) -> None:
    """Send templates/accounts/email/<name>.txt; its first line is the subject.

    A failure is logged and not shown: the visitor sees the same page whatever happens.
    """
    subject, _, body = render_to_string(f"accounts/email/{name}.txt", context).strip().partition("\n")
    try:
        send_mail(subject, body.strip() + "\n", settings.DEFAULT_FROM_EMAIL, [to])
    except Exception:
        logger.exception("Could not send the %s email", name)
