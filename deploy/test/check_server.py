"""Use the running service like a visitor, an owner and an attacker would (GitHub Actions, on a throwaway machine).

    sudo python3 deploy/test/check_server.py first      # sign up by email, upload, alerts, backup
    sudo python3 deploy/test/check_server.py restored   # after everything was deleted and put back

It talks to the server's network address, not to localhost, so that it comes in like a visitor from outside.
"""

import http.client
import json
import re
import socket
import ssl
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STATE = Path("/tmp/dukaan-test.json")
EMAIL, PASSWORD = "owner@example.com", "a-made-up-test-phrase"
SALES = REPO / "examples" / "shop_sales.csv"
HOST = "localhost"  # DUKAAN_DOMAIN in this test

with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
    probe.connect(("192.0.2.1", 9))  # sends nothing; only finds our own address
    ADDRESS = probe.getsockname()[0]


class Browser:
    def __init__(self):
        self.cookies = {}

    def ask(self, method, path, body=None, **headers):
        connection = http.client.HTTPSConnection(HOST, timeout=60)
        connection.sock = ssl._create_unverified_context().wrap_socket(  # noqa: S323 - Caddy's own test certificate
            socket.create_connection((ADDRESS, 443), 10), server_hostname=HOST)
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{name}={value}" for name, value in self.cookies.items())
        connection.request(method, path, body, {"Referer": f"https://{HOST}/", **headers})
        response = connection.getresponse()
        response.body = response.read().decode("utf-8", "replace")
        for line in response.headers.get_all("Set-Cookie") or []:
            name, _, value = line.split(";")[0].partition("=")
            self.cookies[name] = value
        connection.close()
        return response

    def post(self, path, fields, file=None, **headers):
        """Open the page, fill in its form, send it; returns where it leads."""
        page = self.ask("GET", path)
        if page.status == 302:  # the reset page and others move the token out of the address
            path = page.headers["Location"]
            page = self.ask("GET", path)
        token = re.search(r'<main.*?name="csrfmiddlewaretoken" value="([^"]+)"', page.body, re.DOTALL)[1]
        fields = {"csrfmiddlewaretoken": token, **fields}
        if file:
            mark = uuid.uuid4().hex
            parts = [f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in fields.items()]
            parts.append(f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="{file.name}"\r\n\r\n')
            body = "".join(parts).encode() + file.read_bytes() + f"\r\n--{mark}--\r\n".encode()
            headers["Content-Type"] = f"multipart/form-data; boundary={mark}"
        else:
            body = urllib.parse.urlencode(fields)
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        return self.ask("POST", path, body, **headers)


def go(response) -> str:
    assert response.status == 302, (response.status, re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", response.body))[:1500])
    return response.headers["Location"]


def compose(*command, check=True) -> str:
    result = subprocess.run(["docker", "compose", *command], cwd=REPO / "deploy", capture_output=True, text=True, check=False)
    assert not check or result.returncode == 0, (command, result.stdout[-3000:], result.stderr[-3000:])
    return result.stdout + ("" if check else result.stderr)


def inside(service, *command, check=True) -> str:
    return compose("exec", "-T", service, *command, check=check)


def wait_for(what, seconds, look):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if found := look():
            print("ok:", what, flush=True)
            return found
        time.sleep(2)
    raise AssertionError(f"waited {seconds} seconds for: {what}")


def mails(to) -> list[dict]:
    with urllib.request.urlopen("http://127.0.0.1:8025/api/v1/messages?limit=200") as answer:
        found = [m for m in json.load(answer)["messages"] if any(t["Address"] == to for t in m["To"])]
    for mail in found:
        with urllib.request.urlopen(f"http://127.0.0.1:8025/api/v1/message/{mail['ID']}") as answer:
            mail["Text"] = json.load(answer)["Text"]
    return found


def alert(subject, text):
    return lambda: any(subject in m["Subject"] and text in m["Text"] for m in mails("keeper@example.com"))


def upload_and_wait(browser, shop) -> None:
    page = go(browser.post(f"{shop}uploads/new/", {}, file=SALES))

    def finished():
        response = browser.ask("GET", page)
        assert response.status == 200, response.status
        return "Refresh" not in response.headers and response.body
    result = wait_for("the import finished", 240, finished)
    assert "Your dashboard now shows this file" in result, re.sub("<[^>]+>", " ", result)


def dashboard(browser, shop) -> dict:
    files = {}
    for name in ("meta", "summary", "monthly", "stores", "categories", "channels", "quality"):
        response = browser.ask("GET", f"{shop}dashboard/data/{name}.json")
        assert response.status == 200, (name, response.status)
        files[name] = json.loads(response.body)
    everything = files["summary"]["periods"]["all"]
    assert (everything["revenue"], everything["total_orders"]) == (451.45, 64), everything
    return files


def sign_in(browser) -> None:
    assert go(browser.post("/account/login/", {"username": EMAIL, "password": PASSWORD})) == "/shops/"


# --------------------------------------------------------------------------- #
def check_front_door() -> None:
    visitor = Browser()
    plain = http.client.HTTPConnection(ADDRESS, timeout=10)
    plain.request("GET", "/", headers={"Host": HOST})
    assert plain.getresponse().status in (301, 308), "HTTP must lead to HTTPS"
    home = visitor.ask("GET", "/")
    assert home.status == 200 and "Strict-Transport-Security" in home.headers and "Content-Security-Policy" in home.headers
    assert visitor.ask("GET", "/static/core/app.css").status == 200
    assert visitor.ask("GET", "/shops/").status == 302
    assert visitor.ask("POST", "/account/login/", b"x" * 300_000).status == 413
    print("ok: HTTPS, headers, style sheet, size limit")

    # The app must know the visitor's true address, whatever the visitor claims.
    visitor.post("/account/login/", {"username": "nobody@example.com", "password": "wrong"},
                 **{"X-Real-IP": "6.6.6.6", "X-Forwarded-For": "6.6.6.6"})
    seen = inside("web", "python", "manage.py", "shell", "-c",
                  "from accounts.models import Attempt; print('seen', Attempt.objects.latest('created_at').address)")
    assert f"seen {ADDRESS}" in seen, (ADDRESS, seen)
    print("ok: visitors cannot pretend to have another address")


def check_walls() -> None:
    for port in (8000, 5432):
        try:
            socket.create_connection((ADDRESS, port), 2).close()
        except OSError:
            continue
        raise AssertionError(f"port {port} is open to the outside")
    assert inside("worker", "id", "-u").strip() == "10001"
    out = "import socket; socket.create_connection(('1.1.1.1', 443), 5)"
    assert "Error" in inside("worker", "python", "-c", out, check=False), "the worker must not reach the internet"
    inside("web", "python", "-c", out)  # this one may, which shows that the test itself works
    accounts = ("import os, psycopg; psycopg.connect(host='db', user='dukaan_imports', "
                "password=os.environ['PGPASSWORD'], dbname='dukaan_web')")
    assert "permission denied" in inside("worker", "python", "-c", accounts, check=False)
    assert "Read-only file system" in inside("worker", "touch", "/app/x", check=False)
    print("ok: closed ports, no root, imports cannot reach the internet or the accounts")


def first() -> None:
    check_front_door()
    check_walls()

    owner = Browser()
    go(owner.post("/account/signup/", {"email": EMAIL}))
    mail = wait_for("the sign-up email arrived", 30, lambda: mails(EMAIL))[0]
    link = re.search(rf"https://{HOST}(/account/signup/\S+)", mail["Text"])[1]
    go(owner.post(link, {"new_password1": PASSWORD, "new_password2": PASSWORD}))
    shop = go(owner.post("/shops/new/", {"name": "Test Shop", "currency": "USD"}))
    upload_and_wait(owner, shop)
    before = dashboard(owner, shop)
    assert Browser().ask("GET", f"{shop}dashboard/").status == 302
    print("ok: signed up by email, uploaded, and the dashboard is right")

    compose("stop", "worker")
    wait_for("an alert that the worker stopped", 90, alert("Problem", "import worker has stopped"))
    compose("start", "worker")
    wait_for("a message that it is solved", 60, alert("Solved", "well again"))

    print(inside("backup", "bash", "/usr/local/bin/backup.sh", "now"))
    # What leaves the server must be unreadable without the password.
    stored = b"".join(p.read_bytes() for p in Path("/tmp/dukaan-backups").rglob("*") if p.is_file())
    assert len(stored) > 10_000 and EMAIL.encode() not in stored and b"Test Shop" not in stored
    STATE.write_text(json.dumps({"shop": shop, "dashboard": before}))
    print("ok: an encrypted backup")


def restored() -> None:
    state = json.loads(STATE.read_text())
    owner, shop = Browser(), state["shop"]
    sign_in(owner)
    assert "gone None" in inside("web", "python", "manage.py", "shell", "-c", "from django.db import connection as c; "
                                 "x = c.cursor(); x.execute(\"select to_regclass('from_a_newer_version')\"); "
                                 "print('gone', x.fetchone()[0])")
    assert dashboard(owner, shop) == state["dashboard"], "the dashboard is not the same as before"
    print("ok: the same password works and the dashboard is the same")
    upload_and_wait(owner, shop)
    dashboard(owner, shop)
    print("ok: a new upload works after the restore")


def empty() -> None:
    """A new server: nobody can sign in, and it has not replaced the newest backup with an empty one."""
    response = Browser().post("/account/login/", {"username": EMAIL, "password": PASSWORD})
    assert response.status == 200, "everything should be gone"
    assert "nothing to back up" in inside("backup", "bash", "/usr/local/bin/backup.sh", "now")
    print("ok: an empty server, and no empty backup")
    # As if this server ran a newer version than the one that made the backup.
    inside("web", "python", "manage.py", "shell", "-c", "from django.db import connection as c; "
           "c.cursor().execute('create table from_a_newer_version (id int)')")


if __name__ == "__main__":
    {"first": first, "empty": empty, "restored": restored}[sys.argv[1]]()
