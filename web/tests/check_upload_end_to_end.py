"""Check uploads all the way to the dashboards, with a real PostgreSQL and dbt (used by CI).

    cd web
    DUKAAN_DEBUG=1 DUKAAN_WEB_DATABASE=dukaan_web python tests/check_upload_end_to_end.py

Needs the usual PG* variables and an empty database for DUKAAN_WEB_DATABASE; without that variable the
accounts go in SQLite. Two shops upload; two workers run at once. The expected figures are added up
from the files by tests/check_shop_site.py, without the importer. Leaves its shops behind.
"""

import hashlib
import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

WEB = Path(__file__).resolve().parents[1]
REPO = WEB.parent
sys.path.insert(0, str(WEB))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "dukaan_web.settings")

import django  # noqa: E402

django.setup()

from accounts.models import User  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from shops.models import Membership, Shop  # noqa: E402

GOOD = REPO / "examples" / "shop_sales.csv"
MISTAKES = REPO / "examples" / "shop_sales_with_mistakes.csv"
BAD_ROWS = [6, 7, 8, 9, 10]


def new_shop(name: str) -> tuple[Shop, Client]:
    user = User.objects.create_user(f"{uuid.uuid4().hex}@example.com", uuid.uuid4().hex)
    shop = Shop.objects.create(name=name)
    Membership.objects.create(user=user, shop=shop, role=Membership.Role.OWNER)
    client = Client(SERVER_NAME="localhost", enforce_csrf_checks=True)
    client.force_login(user)
    return shop, client


def post(client: Client, page: str, action: str, **data):
    client.get(page)
    response = client.post(action, {**data, "csrfmiddlewaretoken": client.cookies["csrftoken"].value})
    assert response.status_code == 302, (response.status_code, response.content.decode())
    return response.url


def send(shop: Shop, client: Client, source: Path) -> str:
    page = f"/shops/{shop.id}/uploads/new/"
    with source.open("rb") as handle:
        return post(client, page, page, file=handle)


def work() -> None:
    """Two workers at the same time, as separate programs: each file must be done once."""
    command = [sys.executable, str(WEB / "manage.py"), "run_imports", "--once"]
    workers = [subprocess.Popen(command, cwd=WEB) for _ in range(2)]
    assert [worker.wait() for worker in workers] == [0, 0]


def newest(shop: Shop, status: str):
    upload = shop.uploads.first()
    print(f"{shop.name}: {upload.status} {upload.reason} {upload.report.get('rows_imported')} rows")
    assert (upload.status, upload.attempts) == (status, 1), (upload.status, upload.attempts, upload.reason)
    return upload


def check_dashboard(shop: Shop, source: Path) -> None:
    subprocess.run([sys.executable, str(REPO / "tests" / "check_shop_site.py"), str(source), shop.key], check=True)


def fingerprint(shop: Shop) -> dict[str, str]:
    return {str(path.relative_to(shop.site)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(shop.site.rglob("*")) if path.is_file()}


def main() -> None:
    call_command("migrate", verbosity=0)
    first, first_client = new_shop("Same Name")
    second, second_client = new_shop("Same Name")

    send(first, first_client, GOOD)
    page = send(second, second_client, MISTAKES)
    work()
    newest(first, "done")
    check_dashboard(first, GOOD)
    upload = newest(second, "needs_fixing")
    assert [problem["row"] for problem in upload.problems] == BAD_ROWS, upload.problems
    assert not second.site.exists(), "a file with mistakes must not make a dashboard"
    before = fingerprint(first)

    post(second_client, page, f"{page}continue/")
    work()
    newest(second, "done")
    with tempfile.TemporaryDirectory() as folder:
        good_rows = Path(folder) / "good_rows.csv"
        lines = MISTAKES.read_text(encoding="utf-8").splitlines(keepends=True)
        good_rows.write_text("".join(line for number, line in enumerate(lines, start=1) if number not in BAD_ROWS),
                             encoding="utf-8")
        check_dashboard(second, good_rows)
    assert fingerprint(first) == before, "one shop's import changed another shop's dashboard"
    assert first_client.get(page).status_code == 404

    send(second, second_client, MISTAKES)
    before = fingerprint(second)
    work()
    newest(second, "needs_fixing")
    assert fingerprint(second) == before, "a file with mistakes must leave the dashboard as it was"
    print("Uploads reach the right dashboard, and only that one.")


if __name__ == "__main__":
    main()
