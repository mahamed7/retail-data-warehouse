import signal
import threading
import time

from django.core.management.base import BaseCommand
from django.db import DatabaseError, close_old_connections

from core import health
from uploads import imports

PAUSE = 3  # seconds between looks at an empty queue


class Command(BaseCommand):
    help = "Import the sales files that are waiting. Several can run at the same time."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="do what is waiting, then exit")

    def handle(self, *args, once=False, **options):
        previous = None
        if threading.current_thread() is threading.main_thread():
            # A service stop then behaves like Ctrl+C: the import goes back in the queue.
            previous = signal.signal(signal.SIGTERM, signal.default_int_handler)
        try:
            while True:
                worked = self.work(once)
                if not worked:
                    if once:
                        return
                    time.sleep(PAUSE)
        except KeyboardInterrupt:
            self.stderr.write("Stopped.")
        finally:
            if previous is not None:
                signal.signal(signal.SIGTERM, previous)

    def work(self, once: bool) -> bool:
        """One upload; False when none is waiting."""
        try:
            health.beat()
            close_old_connections()
            imports.recover_abandoned()
            upload = imports.claim()
            if upload is None:
                return False
            imports.process(upload)
        except DatabaseError:
            if once:
                raise
            imports.log.exception("the database did not answer; trying again")
            return False
        self.stdout.write(f"{upload.pk}: finished")
        return True
