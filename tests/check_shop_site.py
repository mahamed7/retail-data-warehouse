"""Check shop dashboards against the file they came from (used by CI).

    python tests/check_shop_site.py sales.csv example_shop [another_shop ...]

The expected figures are added up here straight from the file, without the importer.
"""

import csv
import json
import sys
from decimal import Decimal
from pathlib import Path

SHOPS = Path(__file__).resolve().parents[1] / "data" / "shops"

source, *shops = sys.argv[1:]
with open(source, encoding="utf-8") as handle:
    rows = list(csv.DictReader(handle))
paid = [row for row in rows if row["Status"] == "Paid"]
expected = {
    "revenue": float(sum(Decimal(row["Total"].strip("$")) for row in paid)),
    "completed_orders": len({row["Receipt No"] for row in paid}),
    "total_orders": len({row["Receipt No"] for row in rows}),
    "units_sold": float(sum(Decimal(row["Qty"]) for row in paid)),
}
for shop in shops:
    data = SHOPS / shop / "site" / "data"
    summary = json.loads((data / "summary.json").read_text(encoding="utf-8"))["periods"]["all"]
    meta = json.loads((data / "meta.json").read_text(encoding="utf-8"))
    actual = {key: summary[key] for key in expected}
    print(shop, actual)
    assert actual == expected, f"{shop}: expected {expected}"
    assert meta["demo"] is False and meta["business"] != "Dukaan Retail", meta
    assert (data.parent / "index.html").is_file()
