import json
import logging
import time
import urllib.request
from pathlib import Path

from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError

from core import health

log = logging.getLogger("watch")

REPEAT_AFTER = 24 * 3600  # seconds before writing again about something that is still wrong


class Command(BaseCommand):
    help = "Check the service every few minutes and write to DUKAAN_ALERT_EMAIL when something is wrong, and when it is well."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="check once, then exit")
        parser.add_argument("--test", action="store_true", help="send a test email, then exit")

    def handle(self, *args, once=False, test=False, **options):
        if not settings.ALERT_EMAIL:
            raise CommandError("Set DUKAAN_ALERT_EMAIL to the address that should get the alerts.")
        if test:
            write("Test: alerts reach you", "This is only a test. Alerts about your service will come to this address.")
            self.stdout.write("Sent.")
            return
        while True:
            try:
                check()
            except Exception:  # for example the mail server: the next round tries again
                log.exception("the check could not be finished")
                if once:
                    raise
            if once:
                return
            time.sleep(settings.WATCH_SECONDS)


def check() -> dict[str, str]:
    now, found = time.time(), health.problems()
    known = read_known()  # what the owner was told: the key of a problem, and when
    due = [key for key in found if now - known.get(key, 0) > REPEAT_AFTER]
    solved = [key for key in known if key not in found]
    if due:
        write("Problem: " + ", ".join(found), "\n".join(f"- {text}" for text in found.values()))
    elif solved:
        write("Solved: " + ", ".join(solved),
              "\n".join(["Still wrong:", *(f"- {text}" for text in found.values())]) if found else "All is well again.")
    if due or solved:  # only after the email has left, or a problem could go unsaid
        save_known({key: now if due else known[key] for key in found})
    log.info("checked: %s", ", ".join(found) or "all is well")
    if not found:
        ping()
    return found


def ping() -> None:
    """Tell a service outside this server that we are well. When the server itself dies, only that silence shows it."""
    if settings.HEARTBEAT_URL:
        try:
            urllib.request.urlopen(settings.HEARTBEAT_URL, timeout=10).close()  # noqa: S310 - https, checked in settings
        except OSError as error:
            log.warning("the outside heartbeat did not answer: %s", type(error).__name__)  # its address is a secret


def write(subject: str, text: str) -> None:
    send_mail(f"[Dukaan] {subject}", f"{text}\n\nServer: {', '.join(settings.ALLOWED_HOSTS) or 'this computer'}\n",
              None, [settings.ALERT_EMAIL])


def known_file() -> Path:
    return health.status_file("alerts.json")


def read_known() -> dict[str, float]:
    try:
        return json.loads(known_file().read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def save_known(known: dict[str, float]) -> None:
    known_file().parent.mkdir(parents=True, exist_ok=True)
    known_file().write_text(json.dumps(known), encoding="utf-8")
