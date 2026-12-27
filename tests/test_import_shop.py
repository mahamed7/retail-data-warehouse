"""Unit tests for the shop importer. The whole path, down to the dashboard, runs in CI."""

from __future__ import annotations

import csv
import sys
from datetime import date, datetime, time
from decimal import Decimal as D
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))

import import_shop as shop  # noqa: E402
import run_shop  # noqa: E402

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
TODAY = date(2026, 12, 27)
HEAD = ["Date", "Product", "Qty", "Price"]


def build(*rows, **options):
    return shop.build([shop.Sheet("Sales", [list(row) for row in rows])], "Test Shop", today=TODAY, **options)


def reasons(result) -> list[str]:
    return [reason for _, reason, _ in result.rejected]


# --- numbers and money ------------------------------------------------------------------


@pytest.mark.parametrize(("raw", "expected"), [
    ("$1,234.50", "1234.50"), ("1.234,50", "1234.50"), ("5,000", "5000"), ("2,5", "2.5"), (" 7 ", "7"),
    ("5000 SLSH", "5000"), (".5", "0.5"), (1.1, "1.1"), (3, "3"), ("(4.00)", "-4.00"), ("-2", "-2"),
])
def test_numbers(raw, expected) -> None:
    assert shop.parse_number(raw, "price") == D(expected)


@pytest.mark.parametrize("raw", ["two", "1.2.3", "12abc", "1,23,4", "NaN", "1e5", "12,34.5", float("nan"), True])
def test_not_numbers(raw) -> None:
    with pytest.raises(shop.RowProblem, match="is not a number"):
        shop.parse_number(raw, "price")


@pytest.mark.parametrize(("quantity", "price", "total", "discount", "paid"), [
    ("2", "1.50", None, None, "3.00"),
    ("3", None, "1.00", None, "1.00"),  # does not divide evenly
    ("1.5", "1.40", None, None, "2.10"),
    ("0.333", "0.95", None, None, "0.32"),
    ("4", "0.125", None, None, "0.50"),  # price in fractions of a cent
    ("2", "5.00", "9.00", None, "9.00"),  # lower total: a discount was given
    ("2", "5.00", "9.00", "1.00", "9.00"),
    ("2", "5.00", "10.00", "1.00", "9.00"),  # total before discount
    ("2", None, "9.00", "1.00", "9.00"),
    ("7", None, "10.00", None, "10.00"),
    ("0.3333", "3.00", None, None, "1.00"),
])
def test_revenue_is_exactly_what_was_paid(quantity, price, total, discount, paid) -> None:
    stored = shop.work_out_amounts(*(None if v is None else D(v) for v in (quantity, price, total, discount)))
    q, p, off = stored
    assert shop.money(q * p) - off == D(paid)
    assert off >= 0
    assert p == p.quantize(D("0.01")) and q == q.quantize(D("0.001")) and off == off.quantize(D("0.01"))


@pytest.mark.parametrize(("values", "message"), [
    (("-1", "2", None, None), "refund"), (("0", "2", None, None), "quantity is 0"), ((None, "2", None, None), "quantity is empty"),
    (("1", None, None, None), "both empty"), (("1", "2", None, "3"), "more than the sale"),
    (("2", "5", "11", None), "does not match"), (("2", "5", "7", "1"), "does not match"),
    (("1", "99999999999", None, None), "too large"),
])
def test_amounts_that_cannot_be_right(values, message) -> None:
    with pytest.raises(shop.RowProblem, match=message):
        shop.work_out_amounts(*(None if v is None else D(v) for v in values))


def test_mixed_or_unexpected_currency_stops_the_import() -> None:
    with pytest.raises(shop.ImportProblem, match="mixes currencies"):
        build(HEAD, ["2026-01-05", "Tea", 1, "$2"], ["2026-01-05", "Tea", 1, "9000 SLSH"])
    with pytest.raises(shop.ImportProblem, match="Use --currency"):
        build(HEAD, ["2026-01-05", "Tea", 1, "9000 SLSH"])
    assert build(HEAD, ["2026-01-05", "Tea", 1, "9000 SLSH"], currency="SLSH").revenue == 9000


# --- dates ------------------------------------------------------------------------------


@pytest.mark.parametrize(("raw", "expected"), [
    ("2026-01-05", datetime(2026, 1, 5)), ("05/01/2026", datetime(2026, 1, 5)), ("5.1.26", datetime(2026, 1, 5)),
    ("5 Jan 2026", datetime(2026, 1, 5)), ("05-Jan-26", datetime(2026, 1, 5)), ("January 5, 2026", datetime(2026, 1, 5)),
    ("2026-01-05T14:22:10", datetime(2026, 1, 5, 14, 22, 10)), ("05/01/2026 2:30 PM", datetime(2026, 1, 5, 14, 30)),
    (46027, datetime(2026, 1, 5)), (datetime(2026, 1, 5, 9, 1), datetime(2026, 1, 5, 9, 1)), (date(2026, 1, 5), datetime(2026, 1, 5)),
])
def test_dates(raw, expected) -> None:
    assert shop.parse_when(raw, None, "dmy", TODAY) == expected


def test_separate_time_column() -> None:
    for clock in ("14:05", time(14, 5), "2:05 pm"):
        assert shop.parse_when("2026-01-05", clock, "dmy", TODAY) == datetime(2026, 1, 5, 14, 5)


@pytest.mark.parametrize("raw", ["31/02/2026", "yesterday", "", "2027-06-01", "1999-12-31", "05/13/2026"])
def test_bad_dates(raw) -> None:
    with pytest.raises(shop.RowProblem, match="date"):
        shop.parse_when(raw, None, "dmy", TODAY)


def test_date_order_is_judged_from_the_whole_column() -> None:
    assert build(HEAD, ["03/04/2026", "Tea", 1, 2], ["04/25/2026", "Tea", 1, 2]).tables["orders"][0]["order_ts"].startswith("2026-03-04")
    result = build(HEAD, ["03/04/2026", "Tea", 1, 2], ["25/04/2026", "Tea", 1, 2])
    assert result.tables["orders"][0]["order_ts"].startswith("2026-04-03")
    assert not any("day/month" in warning for warning in result.warnings)
    assert any("day/month" in warning for warning in build(HEAD, ["03/04/2026", "Tea", 1, 2]).warnings)
    with pytest.raises(shop.ImportProblem, match="mix"):
        build(HEAD, ["25/04/2026", "Tea", 1, 2], ["04/25/2026", "Tea", 1, 2])


def test_fill_down_dates_only_when_asked() -> None:
    rows = (HEAD, ["2026-01-05", "Tea", 1, 2], ["", "Milk", 1, 2])
    assert reasons(build(*rows)) == ["date is empty"]
    assert not build(*rows, fill_down_dates=True).rejected


# --- columns and files ------------------------------------------------------------------


def test_heading_below_a_title_and_somali_names() -> None:
    result = build(["Dukaanka Hodan"], [], ["Taariikh", "Alaab", "Tirada", "Qiimaha", "Macmiil"],
                   ["05/01/2026", "Shaah", 2, 1.5, "Hodan Warsame"], ["", "Wadarta", "", 3, ""])
    assert result.revenue == 3
    assert [(row, reason) for row, reason, _ in result.rejected] == [(5, "looks like a total line, not a sale")]


def test_columns_can_be_named_by_hand() -> None:
    rows = (["When", "What", "Qty", "Price"], ["2026-01-05", "Tea", 1, 2])
    with pytest.raises(shop.ImportProblem, match="date, product"):
        build(*rows)
    assert build(*rows, overrides={"date": "when", "product": "What"}).revenue == 2
    with pytest.raises(shop.ImportProblem, match="No column is called 'Cost'"):
        build(*rows, overrides={"date": "When", "product": "What", "unit_cost": "Cost"})


@pytest.mark.parametrize("data", [
    "Date;Product;Qty;Price\n2026-01-05;Caf\u00e9;1,5;2,00\n".encode("cp1252"),
    "Date\tProduct\tQty\tPrice\n2026-01-05\tCaf\u00e9\t1.5\t2.00\n".encode("utf-16"),
    "\ufeffDate,Product,Qty,Price\r\n2026-01-05,Caf\u00e9,1.5,2.00\r\n".encode(),
])
def test_csv_encodings_and_separators(data, tmp_path) -> None:
    path = tmp_path / "sales.csv"
    path.write_bytes(data)
    result = shop.build(shop.read_file(path), "Test", today=TODAY)
    assert result.revenue == 3
    assert result.tables["products"][0]["product_name"] == "Caf\u00e9"


def test_row_numbers_match_the_file_even_with_line_breaks_in_cells() -> None:
    rows = shop.read_csv(b'Date,Product,Qty,Price\n2026-01-05,"Tea\nbags",1,2\n2026-01-05,Tea,x,2\n')
    result = shop.build([shop.Sheet("s", rows)], "Test", today=TODAY)
    assert result.rejected[0][0] == 4


def test_excel_file(tmp_path) -> None:
    from openpyxl import Workbook

    book = Workbook()
    book.active.title = "Notes"
    book.active.append(["Remember to order rice"])
    sales = book.create_sheet("January")
    for row in (["My shop"], HEAD + ["Phone"], [datetime(2026, 1, 5), "Tea", 2, 1.5, 634123456], [datetime(2026, 1, 6), "Milk", 1, 2, None]):
        sales.append(row)
    book.create_sheet("February").append(HEAD)
    path = tmp_path / "sales.xlsx"
    book.save(path)
    result = shop.build(shop.read_file(path), "Test", today=TODAY)
    assert (result.sheet, result.revenue, len(result.rejected)) == ("January", 5, 0)
    assert result.tables["customers"][0]["phone"] == "634123456"
    assert any("February" in warning for warning in result.warnings)


@pytest.mark.parametrize(("name", "message"), [("a.xls", "old Excel"), ("a.pdf", "not supported"), ("a.xlsx", "could not be read")])
def test_unusable_files(tmp_path, name, message) -> None:
    (tmp_path / name).write_bytes(b"junk")
    with pytest.raises(shop.ImportProblem, match=message):
        shop.read_file(tmp_path / name)


def test_oversized_files_are_refused_only_when_asked(tmp_path, monkeypatch) -> None:
    from openpyxl import Workbook

    book = Workbook()
    book.active.append(HEAD)
    book.active.append(["2026-01-05", "Milk", 1, 2])
    book.save(tmp_path / "small.xlsx")
    book.active.cell(row=1_048_576, column=16_384, value="x")  # billions of empty cells once filled in
    book.save(tmp_path / "corner.xlsx")
    (tmp_path / "long.csv").write_text("Date,Product,Qty,Price\n" * 30)
    assert len(shop.read_file(tmp_path / "small.xlsx", limit_size=True)[0].rows) == 2
    with pytest.raises(shop.ImportProblem, match="too large: the sheet"):
        shop.read_file(tmp_path / "corner.xlsx", limit_size=True)
    monkeypatch.setattr(shop, "MAX_ROWS", 10)
    with pytest.raises(shop.ImportProblem, match="more than 10 rows"):
        shop.read_file(tmp_path / "long.csv", limit_size=True)
    assert len(shop.read_file(tmp_path / "long.csv")[0].rows) == 30
    monkeypatch.setattr(shop, "MAX_CHARACTERS", 10)
    with pytest.raises(shop.ImportProblem, match="too much text"):
        shop.read_file(tmp_path / "small.xlsx", limit_size=True)
    monkeypatch.setattr(shop, "MAX_UNZIPPED_BYTES", 10)
    with pytest.raises(shop.ImportProblem, match="unpacked"):
        shop.read_file(tmp_path / "small.xlsx", limit_size=True)


def test_damaged_csv_and_absurd_numbers_are_explained(tmp_path) -> None:
    (tmp_path / "a.csv").write_bytes(b'Date,Product\n2026-01-05,"' + b"x" * 200_000 + b'"\n')
    with pytest.raises(shop.ImportProblem, match="CSV file could not be read"):
        shop.read_file(tmp_path / "a.csv")
    assert reasons(build(HEAD, ["2026-01-05", "Milk", "9" * 40, 2])) == ["the amount is too large to be a real sale"]


# --- building ---------------------------------------------------------------------------


def test_receipts_products_and_customers_are_joined_up() -> None:
    head = HEAD + ["Receipt", "Customer", "Phone", "Payment", "Status"]
    result = build(
        head,
        ["2026-01-05", "Tea", 1, 2, "R1", "Hodan Warsame", "063 4123456", "ZAAD", "Paid"],
        ["2026-01-05", " tea ", 1, 3, "R1", "", "", "", ""],
        ["2026-01-06", "Milk", 1, 4, "R1", "H. Warsame", "+252634123456", "Deyn", "Returned"],  # numbering restarted
        ["2026-01-06", "Milk", 1, 4, "", "", "", "", ""],
        ["2026-01-06", "Milk", 1, 4, "", "", "", "", ""],
    )
    assert not result.rejected
    assert [o["payment_method"] for o in result.tables["orders"]] == ["zaad", "deyn", "not_recorded", "not_recorded"]
    assert [p["product_name"] for p in result.tables["products"]] == ["tea", "Milk"]
    assert result.tables["products"][0]["unit_price"] == 3
    assert len(result.tables["customers"]) == 1
    assert result.revenue == 13  # the returned order does not count


def test_unknown_status_and_formula_like_text(tmp_path) -> None:
    result = build(HEAD + ["Status"], ["2026-01-05", "=HYPERLINK(1)", 1, 2, "maybe"])
    assert "status 'maybe' is not known" in reasons(result)[0]
    shop.write_rejected(result, tmp_path / "r.csv")
    row = list(csv.reader((tmp_path / "r.csv").open(encoding="utf-8-sig")))[1]
    assert row[0] == "2" and row[3] == "'=HYPERLINK(1)"


# --- command line -----------------------------------------------------------------------


def paid_total(path: Path) -> D:
    with path.open(encoding="utf-8") as handle:
        return sum((D(r["Total"].strip("$")) for r in csv.DictReader(handle) if r["Status"] == "Paid"), D(0))


def test_example_file_imports_to_the_cent(tmp_path) -> None:
    source = EXAMPLES / "shop_sales.csv"
    assert shop.main([str(source), "--shop", "Example", "--out", str(tmp_path)]) == 0
    result = shop.build(shop.read_file(source), "Example")
    assert result.revenue == paid_total(source)
    assert sorted(p.name for p in (tmp_path / "extracts").iterdir()) == sorted(f"{n}.csv" for n in shop.OUTPUT_COLUMNS)


def test_mistakes_block_the_import_until_accepted(tmp_path, capsys) -> None:
    command = [str(EXAMPLES / "shop_sales_with_mistakes.csv"), "--shop", "Example", "--out", str(tmp_path)]
    assert shop.main(command) == 2
    assert not (tmp_path / "extracts").exists()
    assert "row 6: date '31/02/2026' is not a date" in capsys.readouterr().out
    assert len((tmp_path / "rejected_rows.csv").read_text(encoding="utf-8-sig").splitlines()) == 6
    assert shop.main([*command, "--skip-bad-rows"]) == 0


def test_shop_ids_never_collide() -> None:
    names = ["Hodan Mini Market", "Hodan Mini-Market", "hodan mini_market", "Dukaan \u00c9", "Dukaan", "\u0634\u0627\u0647", "x" * 60, "x" * 61]
    ids = [run_shop.shop_id(name) for name in names]
    assert ids[0] == "hodan_mini_market"
    assert len(set(ids)) == len(ids)
    assert all(len(f"shop_{i}") <= 63 and i.replace("_", "").isalnum() and i.isascii() for i in ids)


def test_growth_only_compares_full_years() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "dashboard"))
    from export_data import complete_years

    assert complete_years([2024, 2025], "2024-01-01", "2025-12-31") == [2024, 2025]
    assert complete_years([2024, 2025, 2026], "2024-06-10", "2026-03-28") == [2025]
    assert complete_years([2026], "2026-01-03", "2026-03-28") == []


def test_real_shop_figures_cannot_go_in_the_public_folder() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "dashboard"))
    import export_data

    with pytest.raises(SystemExit):
        export_data.parse_args(["--business", "Hodan"])
    assert export_data.parse_args(["--business", "Hodan", "--out", "elsewhere"]).business == "Hodan"


def test_web_app_ids_are_checked():
    import argparse

    import run_shop

    assert run_shop.explicit_id("w_0a1b") == "w_0a1b"
    for bad in ("", "../x", "A", "a-b", "a" * 51):
        with pytest.raises(argparse.ArgumentTypeError):
            run_shop.explicit_id(bad)
