"""From a shop's sales file to its own private dashboard, in one command.

    python pipeline/run_shop.py sales.xlsx --shop "Hodan Mini Market"

Steps: import the file, load it, run the quality gate, build and test the warehouse, and
write the dashboard. Each shop gets its own database (``shop_<name>``) and its own folder
(``data/shops/<name>/``, never committed), so shops cannot mix with each other or with the
public demo. Running it again with a newer file replaces the shop's earlier figures.

The connection uses the usual PGHOST, PGPORT, PGUSER and PGPASSWORD variables. PGDATABASE is
ignored on purpose: the shop's database is chosen from its name.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import psycopg
from psycopg import sql

sys.path.insert(0, str(Path(__file__).resolve().parent))

import import_shop  # noqa: E402
import load_raw  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
SHOPS_DIR = REPO / "data" / "shops"
SITE_FILES = ("index.html", "app.js", "styles.css")


def shop_id(name: str) -> str:
    """Folder and database name: readable, and different for every different shop name."""
    readable = re.sub(r"[^a-z0-9]+", "_", name.casefold()).strip("_")[:30]
    if readable and readable.replace("_", " ") == name.casefold():
        return readable
    # Something was dropped (an accent, a long name), so add a fingerprint to stay unique.
    return f"{readable or 'shop'}_{hashlib.sha256(name.casefold().encode()).hexdigest()[:8]}"


def explicit_id(value: str) -> str:
    if not re.fullmatch(r"[a-z0-9_]{1,50}", value):
        raise argparse.ArgumentTypeError("use up to 50 lowercase letters, digits and underscores")
    return value


def ensure_database(name: str) -> None:
    params = {**load_raw.connection_params(os.environ), "dbname": "postgres"}
    with psycopg.connect(autocommit=True, **params) as conn:
        if not conn.execute("select 1 from pg_database where datname = %s", (name,)).fetchone():
            conn.execute(sql.SQL("create database {}").format(sql.Identifier(name)))


def dbt_command() -> str:
    beside_python = shutil.which("dbt", path=str(Path(sys.executable).parent))
    return os.environ.get("DUKAAN_DBT") or beside_python or shutil.which("dbt") or "dbt"


def write_site(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name in SITE_FILES:
        shutil.copyfile(REPO / "dashboard" / name, folder / name)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import a shop's sales file and build its private dashboard.")
    import_shop.add_import_arguments(parser)
    parser.add_argument("--id", type=explicit_id,
                        help="folder and database name (default: from the shop's name); the web app sets it")
    args = parser.parse_args(argv)

    identifier = args.id or shop_id(args.shop)
    database = f"shop_{identifier}"
    args.out = SHOPS_DIR / identifier
    site = args.out / "site"

    code = import_shop.run(args)
    if code:
        return code

    try:
        ensure_database(database)
    except psycopg.Error as error:
        print(f"Could not reach PostgreSQL: {error}", file=sys.stderr)
        return 1

    python = sys.executable
    warehouse = REPO / "warehouse"
    steps: list[tuple[str, list[str], Path]] = [
        ("Loading", [python, str(REPO / "pipeline/load_raw.py"), "--data-dir", str(args.out / "extracts")], REPO),
        ("Checking", [python, str(REPO / "pipeline/check_raw.py"), "--report-dir", str(args.out / "quality")], REPO),
        # --full-refresh: the new file replaces the old one, so sales that are gone must go here too.
        ("Building", [dbt_command(), "build", "--full-refresh", "--profiles-dir", ".",
                      "--target-path", str(args.out / "dbt"), "--log-path", str(args.out / "dbt")], warehouse),
        ("Writing the dashboard", [python, str(REPO / "dashboard/export_data.py"), "--out", str(site / "data"),
                                   f"--business={args.shop}", f"--currency={args.currency}"], REPO),
    ]
    env = {**os.environ, "PGDATABASE": database}
    for label, command, folder in steps:
        print(f"\n== {label}", flush=True)
        if subprocess.run(command, cwd=folder, env=env, check=False).returncode:
            print(f"\n{label} failed, so the dashboard was not updated. The messages above say why.", file=sys.stderr)
            return 1
    write_site(site)
    print(f"\nDone. To see the dashboard on this computer:\n"
          f'  python -m http.server 8000 --bind 127.0.0.1 --directory "{site}"\n'
          "then open http://localhost:8000")
    return 0


if __name__ == "__main__":
    sys.exit(main())
