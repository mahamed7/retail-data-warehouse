"""Runs one command and makes sure it cannot outlive its time limit or the worker that asked for it.

    python guard.py SECONDS command [argument ...]

The worker holds the other end of our standard input. When the worker is killed, however brutally,
that pipe closes and the command and everything it started are stopped here. That is why a worker may
safely take over an import whose time is up: nothing of the old one can still be writing.

It also limits the command's memory (Linux) and keeps the files it makes private.

Exit code: the command's own, or 124 when it was stopped. Uses nothing from Django, so it starts fast.
"""

import os
import signal
import subprocess
import sys
import threading
import time

STOPPED = 124
# Address space for each process, on Linux. The importer's own limits stop a hostile file far below this; it is
# for what they miss. Not lower, because Python and dbt reserve much more than they use (8 MB of stack and up
# to 64 MB of heap for every thread) and dbt must never fail for that.
MEMORY_LIMIT = 3 * 1024**3


def stop_tree(child: subprocess.Popen) -> None:
    if os.name == "nt":
        if child.poll() is None:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(child.pid)], capture_output=True, check=False)
    else:
        try:
            os.killpg(child.pid, signal.SIGKILL)  # also anything left behind by a command that has ended
        except ProcessLookupError:
            pass
    child.wait()


def main() -> int:
    deadline = time.monotonic() + float(sys.argv[1])
    # Ctrl+C and a service stop also reach us; ignore them, because the closing pipe is what ends the work.
    # A handler, not SIG_IGN: the command would inherit that.
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda *_: None)

    # A shop's folder holds customers' names and phone numbers. The web server reads the dashboards in it, so it
    # must run as the same user as the worker.
    os.umask(0o077)

    worker_gone = threading.Event()

    def watch() -> None:
        while os.read(0, 1):  # returns nothing once the worker's end is closed
            pass
        worker_gone.set()

    if sys.platform == "linux":
        import resource

        hard = resource.getrlimit(resource.RLIMIT_AS)[1]
        limit = MEMORY_LIMIT if hard == resource.RLIM_INFINITY else min(MEMORY_LIMIT, hard)
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))  # the command inherits it

    child = subprocess.Popen(sys.argv[2:], stdin=subprocess.DEVNULL, start_new_session=os.name != "nt")
    threading.Thread(target=watch, daemon=True).start()
    try:
        while child.poll() is None:
            if worker_gone.wait(0.2) or time.monotonic() > deadline:
                return STOPPED
        return child.returncode if child.returncode >= 0 else 1
    finally:
        stop_tree(child)


if __name__ == "__main__":
    sys.exit(main())
