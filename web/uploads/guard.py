"""Runs one command and makes sure it cannot outlive its time limit or the worker that asked for it.

    python guard.py SECONDS command [argument ...]

The worker holds the other end of our standard input. When the worker is killed, however brutally,
that pipe closes and the command and everything it started are stopped here. That is why a worker may
safely take over an import whose time is up: nothing of the old one can still be writing.

Exit code: the command's own, or 124 when it was stopped. Uses nothing from Django, so it starts fast.
"""

import os
import signal
import subprocess
import sys
import threading
import time

STOPPED = 124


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

    worker_gone = threading.Event()

    def watch() -> None:
        while os.read(0, 1):  # returns nothing once the worker's end is closed
            pass
        worker_gone.set()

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
