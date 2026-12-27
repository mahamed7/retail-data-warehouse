"""Turn a shop's own sales file (CSV or Excel) into the extracts the warehouse loads.

A shop keeps one flat list of sales: a date, a product, how many and for how much. This
module finds those columns, cleans each value and writes the five files described in
``docs/data-contract.md`` (stores, products, customers, orders, order_items).

Nothing is dropped quietly. A row that cannot be understood is listed in
``rejected_rows.csv`` with its row number and the reason, and the import stops until the
file is fixed or the caller accepts leaving those rows out (``--skip-bad-rows``).

Usage::

    python pipeline/import_shop.py sales.xlsx --shop "Hodan Mini Market" --out data/shops/hodan

Exit codes: 0 imported, 1 the file could not be used, 2 some rows need fixing.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import zipfile
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from xml.parsers import expat

CENT = Decimal("0.01")
GRAM = Decimal("0.001")
TOLERANCE = Decimal("0.01")
MAX_MONEY = Decimal("9999999999.99")  # numeric(12, 2) in the warehouse
MAX_QUANTITY = Decimal("999999999.999")  # numeric(12, 3)
EARLIEST_SALE = date(2000, 1, 1)
HEADER_SEARCH_ROWS = 20

# Used with --limit-size, for files from people we do not know. A real sales book is far smaller;
# a small file made to fill the computer's memory is not.
MAX_UNZIPPED_BYTES = 200 * 1024 * 1024
MAX_ROWS = 300_000
MAX_CELLS = 5_000_000
MAX_COLUMNS = 200
MAX_CHARACTERS = 100_000_000
MAX_CELL_CHARACTERS = 1_000_000  # Excel allows 32,767
MAX_TAGS = 10_000_000  # time: about 3 for each cell
MAX_TAGS_HELD = 1_500_000  # memory: one for each row or different text
MAX_TAGS_IN_ROW = 70_000  # a full row has 16,384 cells of up to 4 tags
MAX_TAGS_READ_WHOLE = 200_000  # styles are the largest: up to 65,000 of about 3 tags

EXCEL_ROWS = 1_048_576
SHOWN = 100  # characters of a value repeated in a message
KEPT = 500  # characters of a cell in rejected_rows.csv; one long text can stand in every row

# Column names shops use, in English and Somali. Compared in lower case, letters and digits only.
SYNONYMS: dict[str, tuple[str, ...]] = {
    "date": ("date", "sale date", "order date", "transaction date", "datetime", "date time", "day",
             "taariikh", "taariikhda"),
    "time": ("time", "sale time", "saacad", "saacadda"),
    "receipt": ("receipt", "receipt no", "receipt number", "invoice", "invoice no", "invoice number",
                "order id", "order no", "order number", "bill no", "transaction id", "rasiid", "rasiidh"),
    "product": ("product", "product name", "item", "item name", "description", "goods",
                "alaab", "alaabta", "badeecad", "badeecadda"),
    "sku": ("sku", "barcode", "product code", "item code", "code"),
    "category": ("category", "department", "product category", "nooca", "qaybta"),
    "quantity": ("quantity", "qty", "units", "pieces", "pcs", "quantity sold", "tirada", "tiro"),
    "unit_price": ("unit price", "price", "selling price", "sale price", "price each", "rate",
                   "qiime", "qiimaha"),
    "total": ("total", "amount", "line total", "total amount", "total price", "sales", "net amount",
              "wadarta", "wadar"),
    "discount": ("discount", "discount amount", "qiimo dhimis"),
    "unit_cost": ("unit cost", "cost", "cost price", "buying price", "purchase price"),
    "customer": ("customer", "customer name", "client", "buyer", "macmiil", "macmiilka"),
    "phone": ("phone", "phone number", "mobile", "telephone", "customer phone", "tel",
              "telefoon", "taleefan", "telefoonka"),
    "email": ("email", "e mail", "customer email"),
    "payment": ("payment", "payment method", "payment type", "paid by", "method", "lacag bixinta"),
    "store": ("store", "shop", "branch", "store name", "location", "outlet", "dukaan", "laan", "laanta"),
    "channel": ("channel", "sales channel", "order type"),
    "status": ("status", "order status", "sale status"),
}
PAYMENT_NAMES = {"zaad service": "zaad", "zaad": "zaad", "e dahab": "edahab", "edahab": "edahab",
                 "cash": "cash", "caddaan": "cash", "card": "card", "credit card": "card",
                 "debit card": "card", "visa": "card", "mastercard": "card"}
STATUS_NAMES = {
    **dict.fromkeys(("completed", "complete", "paid", "done", "sold", "ok"), "completed"),
    **dict.fromkeys(("cancelled", "canceled", "void", "voided"), "cancelled"),
    **dict.fromkeys(("returned", "return", "refund", "refunded"), "returned"),
}
CURRENCY_MARKS = {"$": "USD", "usd": "USD", "us$": "USD", "slsh": "SLSH", "sl": "SLSH", "slsh.": "SLSH",
                  "sos": "SOS", "sh.so.": "SOS", "etb": "ETB", "br": "ETB", "€": "EUR", "eur": "EUR",
                  "£": "GBP", "gbp": "GBP"}
MONTHS = {name: i for i, names in enumerate((
    ("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"), ("may",),
    ("jun", "june"), ("jul", "july"), ("aug", "august"), ("sep", "sept", "september"),
    ("oct", "october"), ("nov", "november"), ("dec", "december")), start=1) for name in names}

OUTPUT_COLUMNS: dict[str, tuple[str, ...]] = {
    "stores": ("store_id", "store_name", "city", "region", "store_type", "opened_date"),
    "products": ("product_id", "sku", "product_name", "category", "subcategory",
                 "unit_cost", "unit_price", "is_active"),
    "customers": ("customer_id", "first_name", "last_name", "email", "phone", "city", "signup_date"),
    "orders": ("order_id", "customer_id", "store_id", "order_ts", "channel",
               "payment_method", "status", "updated_at"),
    "order_items": ("order_item_id", "order_id", "product_id", "quantity", "unit_price", "discount_amount"),
}


class ImportProblem(Exception):
    """The whole file cannot be used; the message tells the shop what to change."""


class RowProblem(Exception):
    """One row cannot be used; the message tells the shop what to change."""


# --------------------------------------------------------------------------- #
# Reading files
# --------------------------------------------------------------------------- #
@dataclass
class Sheet:
    name: str
    rows: list[list[Any]]  # as in the file, so rows[0] is row 1


def too_large(what: str) -> ImportProblem:
    return ImportProblem(f"The file is too large: {what}. Delete empty rows and columns, or split it.")


def not_from_excel() -> ImportProblem:
    """The XML defines entities: harmless files never do, hostile ones unpack themselves or read our disk with it."""
    return ImportProblem("This file contains instructions that Excel never writes. Open it in Excel, save it again "
                         "as .xlsx and use the new file.")


def read_file(path: Path, limit_size: bool = False) -> list[Sheet]:
    if not path.is_file():
        raise ImportProblem(f"The file {path} does not exist.")
    kind = path.suffix.lower()
    if kind in (".xlsx", ".xlsm"):
        return read_excel(path, limit_size)
    if kind == ".xls":
        raise ImportProblem("This is an old Excel file (.xls). Open it in Excel and save it as .xlsx or CSV.")
    if kind in (".csv", ".txt", ".tsv"):
        data = path.read_bytes()
        if limit_size and data.count(b"\n") + data.count(b"\r") > 2 * MAX_ROWS:  # a line may end in both
            raise too_large(f"it has more than {MAX_ROWS} rows")
        try:
            rows = read_csv(data)
        except (csv.Error, UnicodeError) as error:
            raise ImportProblem(f"The CSV file could not be read ({error}). Is it damaged?") from error
        if limit_size:
            for number, row in enumerate(rows, start=1):
                if any(row[MAX_COLUMNS:]):  # empty columns at the end do no harm
                    raise too_large(f"the sheet '{path.name}' has {number} rows and {len(row)} columns")
        return [Sheet(path.name, rows)]
    raise ImportProblem(f"Files ending in '{kind}' are not supported. Save the file as .xlsx or .csv.")


class CheckedArchive(zipfile.ZipFile):
    """An .xlsx whose XML is counted before openpyxl builds objects from it, about 100 bytes for a 4-byte tag."""

    freed = "row"  # the element openpyxl empties as soon as it has read it; everything else stays in memory

    def open(self, name: Any, *args: Any, **kwargs: Any) -> Any:  # read piece by piece: sheets and texts
        self.check(name, self.freed)
        return super().open(name, *args, **kwargs)

    def read(self, name: Any, pwd: bytes | None = None) -> bytes:  # read whole: styles, the list of sheets, ...
        self.check(name, None)
        with super().open(name) as source:
            return source.read()

    def check(self, name: str, freed: str | None) -> None:
        checked: set[Any] = self.__dict__.setdefault("checked", set())
        if (name, freed) not in checked:
            with super().open(name) as source:
                check_xml(source, freed)
            checked.add((name, freed))


def check_xml(source: Any, freed: str | None) -> None:
    tags = held = in_row = depth = row_depth = run = characters = given = 0
    most = MAX_TAGS_HELD if freed else MAX_TAGS_READ_WHOLE
    freed = f"http://schemas.openxmlformats.org/spreadsheetml/2006/main {freed}"

    def start(name: str, _attributes: Any) -> None:
        nonlocal tags, held, in_row, depth, row_depth, run
        tags += 1
        depth += 1
        run = 0
        if row_depth:
            in_row += 1
        else:
            held += 1
            if name == freed:
                row_depth, in_row = depth, 0
        if held > most or in_row > MAX_TAGS_IN_ROW or tags > MAX_TAGS:
            raise too_large("it is too big when unpacked")

    def end(_name: str) -> None:
        nonlocal depth, row_depth, run
        if depth == row_depth:
            row_depth = 0
        depth -= 1
        run = 0

    def words(data: str) -> None:
        nonlocal run, characters
        run += len(data)
        characters += len(data)
        if run > MAX_CELL_CHARACTERS or characters > MAX_CHARACTERS:
            raise too_large("it has too much text")

    def doctype(*_: Any) -> None:
        raise not_from_excel()

    parser = expat.ParserCreate(None, " ")
    parser.buffer_text = True
    parser.StartElementHandler, parser.EndElementHandler, parser.CharacterDataHandler = start, end, words
    parser.StartDoctypeDeclHandler = doctype
    try:
        while data := source.read(1 << 16):
            parser.Parse(data)
            given += len(data)
            if given - parser.CurrentByteIndex > MAX_CELL_CHARACTERS:  # one endless tag or comment
                raise too_large("it is too big when unpacked")
        parser.Parse(b"", True)
    except expat.ExpatError:
        pass  # not XML, or damaged: openpyxl stops at the same place and says so


def read_excel(path: Path, limit_size: bool = False) -> list[Sheet]:
    from openpyxl.reader.excel import ExcelReader  # only needed for Excel files

    class Reader(ExcelReader):
        def read_strings(self) -> None:
            self.archive.freed = "si"
            super().read_strings()
            self.archive.freed = "row"

        def read_chartsheet(self, *_: Any) -> None:
            pass  # a chart holds no sales

    reader = None
    try:
        # Read-only, so only cells with a value take memory: openpyxl's normal reader also makes an object
        # for every empty or merged cell, and a 5 KB file can ask for billions.
        reader = Reader(path, read_only=True, data_only=True, keep_links=False)
        if limit_size:
            if sum(entry.file_size for entry in reader.archive.infolist()) > MAX_UNZIPPED_BYTES:
                raise too_large("it is too big when unpacked")  # Python never unpacks more than was declared
            reader.archive.close()
            reader.archive = CheckedArchive(path)
        reader.read()
        used: Counter[str] = Counter()
        return [read_sheet(sheet, used, limit_size) for sheet in reader.wb.worksheets if sheet.sheet_state == "visible"]
    except (ImportProblem, MemoryError):
        raise
    except Exception as error:
        error = error.__cause__ or error  # openpyxl wraps the real reason in advice for programmers
        if type(error).__module__ == "defusedxml.common":
            raise not_from_excel() from error
        raise ImportProblem(f"Excel could not be read ({error}). Is it password protected or damaged?") from error
    finally:
        if reader:
            reader.archive.close()  # or Windows keeps the file locked


def read_sheet(sheet: Any, used: Counter[str], limit_size: bool) -> Sheet:
    """The values of a sheet, each where its own address says.

    openpyxl's read-only rows are not used: they trust the size written in the file, skip rows that are out
    of order and show what is hidden under merged cells. Its cell parser is the one its normal reader uses.
    """
    from openpyxl.worksheet._reader import WorkSheetParser

    book, rows = sheet.parent, {}
    with sheet._get_source() as source:
        parser = WorkSheetParser(source, sheet._shared_strings, data_only=True, epoch=book.epoch,
                                 date_formats=book._date_formats, timedelta_formats=book._timedelta_formats)
        for _, cells in parser.parse():
            parser.row_dimensions.clear()  # row heights
            for cell in cells:
                number, column, value = cell["row"], cell["column"], cell["value"]
                if number > EXCEL_ROWS:
                    raise ValueError(f"there is no row {number} in Excel")
                if value is None:
                    if number in rows:
                        rows[number].pop(column, None)
                    continue
                rows.setdefault(number, {})[column] = value
                if limit_size:
                    used["cells"] += 1
                    used["characters"] += len(value) if isinstance(value, str) else 0
                    if column > MAX_COLUMNS or used["cells"] > MAX_CELLS:
                        raise too_large(f"the sheet '{sheet.title}' has {number} rows and {column} columns")
                    if used["characters"] > MAX_CHARACTERS:  # Excel stores a repeated text only once
                        raise too_large("it has too much text")
            if limit_size and len(rows) > MAX_ROWS:
                raise too_large(f"it has more than {MAX_ROWS} rows")

    for merged in parser.merged_cells.mergeCell if parser.merged_cells else ():  # Excel shows only the first cell
        left, top, right, bottom = merged.bounds
        covered = range(top, bottom + 1) if bottom - top < len(rows) else list(rows)
        used["merged"] += len(covered)
        if limit_size and used["merged"] > MAX_CELLS:
            raise too_large("it is too big when unpacked")
        for number in covered:
            for column in [at for at in rows.get(number, ()) if top <= number <= bottom and left <= at <= right]:
                if (number, column) != (top, left):
                    del rows[number][column]

    filled = []
    for number in range(1, max(rows, default=0) + 1):
        cells = rows.pop(number, None)
        filled.append([cells.get(column) for column in range(1, max(cells) + 1)] if cells else [])
    return Sheet(sheet.title, filled)


def decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")  # Excel's "CSV" on Windows


def read_csv(data: bytes) -> list[list[Any]]:
    text = decode(data)
    sample = [line for line in text.splitlines() if line.strip()][:HEADER_SEARCH_ROWS]
    # The separator is the one that splits the most lines into the same number of columns.
    def score(separator: str) -> tuple[int, int]:
        widths = Counter(len(row) for row in csv.reader(sample, delimiter=separator) if len(row) > 1)
        width, lines = max(widths.items(), key=lambda item: (item[1], item[0]), default=(0, 0))
        return lines, width
    separator = max(",;\t|", key=score)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=separator)
    rows: list[list[Any]] = []
    for row in reader:
        # Keep row numbers equal to line numbers when a quoted value spans several lines.
        rows.extend([] for _ in range(reader.line_num - len(rows) - 1))
        rows.append(row)
    return rows


# --------------------------------------------------------------------------- #
# Finding the columns
# --------------------------------------------------------------------------- #
def simplify(value: Any) -> str:
    return " ".join(re.sub(r"[\W_]+", " ", str(value if value is not None else "").casefold()).split())


KNOWN_NAMES = {key: [simplify(name) for name in names] for key, names in SYNONYMS.items()}
NAME_TO_FIELD = {simplify(name): key for key, names in SYNONYMS.items() for name in names}


def match_header(row: Sequence[Any], overrides: Mapping[str, str]) -> dict[str, int]:
    """Field -> column position. Explicit choices win over recognised names."""
    names: dict[str, list[int]] = {}
    for i, cell in enumerate(row):
        names.setdefault(re.sub(r" (usd|slsh|sos|etb)$", "", simplify(cell)), []).append(i)
    columns: dict[str, int] = {}
    for key, wanted in overrides.items():
        exact = [i for i, cell in enumerate(row) if simplify(cell) == simplify(wanted)]
        if exact:
            columns[key] = exact[0]
    taken = set(columns.values())
    for key, synonyms in KNOWN_NAMES.items():
        if key in columns:
            continue
        for synonym in synonyms:  # in order, so the most specific common name wins
            position = next((i for i in names.get(synonym, ()) if i not in taken), None)
            if position is not None:
                columns[key] = position
                taken.add(position)
                break
    return columns


def find_table(sheets: Sequence[Sheet], overrides: Mapping[str, str], wanted: str | None) -> tuple[Sheet, int, dict[str, int], list[str]]:
    """The sheet, header row and columns holding the sales, plus other sheets that look like sales."""
    if wanted is not None:
        sheets = [sheet for sheet in sheets if simplify(sheet.name) == simplify(wanted)]
        if not sheets:
            raise ImportProblem(f"There is no sheet called '{wanted}'.")
    found: list[tuple[Sheet, int, dict[str, int]]] = []
    best: dict[str, int] = {}
    for sheet in sheets:
        for number, row in enumerate(sheet.rows[:HEADER_SEARCH_ROWS]):
            columns = match_header(row, overrides)
            if len(columns) > len(best):
                best = columns
            if {"date", "product", "quantity"} <= columns.keys() and columns.keys() & {"unit_price", "total"}:
                found.append((sheet, number, columns))
                break
    if not found:
        missing = [name for name in ("date", "product", "quantity") if name not in best]
        if not best.keys() & {"unit_price", "total"}:
            missing.append("price or total")
        raise ImportProblem(
            f"Could not find a column for: {', '.join(missing)}. The file needs a heading row with a date, "
            "product, quantity, and a price or total. If yours have other names, point to them, "
            'for example --map product="Item sold".')
    sheet, number, columns = found[0]
    unknown = [key for key, name in overrides.items() if key not in columns or simplify(sheet.rows[number][columns[key]]) != simplify(name)]
    if unknown:
        raise ImportProblem(f"No column is called '{overrides[unknown[0]]}' (chosen for {unknown[0]}).")
    return sheet, number, columns, [other.name for other, _, _ in found[1:]]


# --------------------------------------------------------------------------- #
# Cleaning values
# --------------------------------------------------------------------------- #
def text(value: Any) -> str:
    """Cell as tidy text; Excel's 634123456.0 becomes 634123456."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return " ".join(str(value).split())


def shown(value: Any) -> str:
    """A value as a message repeats it: enough to find it in the file."""
    value = text(value)
    return value if len(value) <= SHOWN else f"{value[:SHOWN]}\u2026"


def currency_of(value: Any) -> str | None:
    """Currency named in an amount such as '$5' or '5,000 SLSH'."""
    if not isinstance(value, str):
        return None
    mark = re.sub(r"[\d\s,'+-]|(?<=\d)\.(?=\d)", "", value).casefold()
    return CURRENCY_MARKS.get(mark)


def parse_number(value: Any, label: str) -> Decimal | None:
    if value is None or text(value) == "":
        return None
    if isinstance(value, bool):
        raise RowProblem(f"{label} '{value}' is not a number")
    if isinstance(value, (int, float, Decimal)):
        number = Decimal(str(value))
        if not number.is_finite():
            raise RowProblem(f"{label} '{value}' is not a number")
        return number
    raw = text(value)
    body = raw.casefold()
    for mark in sorted(CURRENCY_MARKS, key=len, reverse=True):
        if body.startswith(mark):
            body = body[len(mark):]
            break
        if body.endswith(mark):
            body = body[: -len(mark)]
            break
    body = re.sub(r"[\s']", "", body)
    negative = body.startswith("-") or (body.startswith("(") and body.endswith(")"))
    body = body.strip("-()+")
    if "," in body and "." in body:
        thousands, point = (",", ".") if body.rfind(".") > body.rfind(",") else (".", ",")
        whole = body.split(point)[0]
        if body.count(point) != 1 or not re.fullmatch(rf"\d{{1,3}}({re.escape(thousands)}\d{{3}})+", whole):
            raise RowProblem(f"{label} '{shown(raw)}' is not a number")
        body = body.replace(thousands, "").replace(point, ".")
    elif re.fullmatch(r"\d{1,3}(,\d{3})+", body):
        body = body.replace(",", "")
    elif body.count(",") == 1:
        body = body.replace(",", ".")
    if not re.fullmatch(r"\d+(\.\d*)?|\.\d+", body):
        raise RowProblem(f"{label} '{shown(raw)}' is not a number")
    return -Decimal(body) if negative else Decimal(body)


NUMERIC_DATE = re.compile(r"(\d{1,2})[/.\- ](\d{1,2})[/.\- ](\d{4}|\d{2})")


def detect_date_order(values: Iterable[Any]) -> tuple[str, bool]:
    """('dmy' or 'mdy', certain?) judged from the whole column: 25/03 can only be day first."""
    day_first = month_first = numeric = 0
    for value in values:
        match = NUMERIC_DATE.match(value.strip()) if isinstance(value, str) else None
        if match:
            numeric += 1
            day_first += int(match[1]) > 12
            month_first += int(match[2]) > 12
    if day_first and month_first:
        raise ImportProblem(
            f"The dates mix day/month/year ({day_first} rows) and month/day/year ({month_first} rows), so dates "
            "like 03/04/2025 cannot be trusted. Use one style, or choose with --date-order dmy or mdy.")
    return ("mdy" if month_first else "dmy"), bool(day_first or month_first or not numeric)


def parse_when(value: Any, clock: Any, order: str, today: date) -> datetime:
    """Date (and time, when known) of a sale."""
    if isinstance(value, datetime):
        moment = value.replace(tzinfo=None)
    elif isinstance(value, date):
        moment = datetime.combine(value, time())
    elif isinstance(value, (int, float)) and not isinstance(value, bool) and 36526 <= value < 80000:
        moment = datetime(1899, 12, 30) + timedelta(days=float(value))  # Excel's day number
    else:
        moment = parse_date_text(text(value), order)
    if clock is not None and text(clock):
        moment = datetime.combine(moment.date(), parse_clock(clock))
    if moment.date() > today + timedelta(days=1):
        raise RowProblem(f"date {moment.date()} is in the future")
    if moment.date() < EARLIEST_SALE:
        raise RowProblem(f"date {moment.date()} is before {EARLIEST_SALE.year}")
    return moment.replace(microsecond=0)


def parse_date_text(raw: str, order: str) -> datetime:
    problem = RowProblem(f"date '{shown(raw)}' is not a date" if raw else "date is empty")
    if not raw:
        raise problem
    rest = ""
    if match := re.match(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", raw):
        year, month, day = (int(part) for part in match.groups())
    elif match := NUMERIC_DATE.match(raw):
        first, second, year = (int(part) for part in match.groups())
        day, month = (first, second) if order == "dmy" else (second, first)
    elif match := re.match(r"(\d{1,2})[-/. ]*([A-Za-z]{3,9})[-/., ]*(\d{4}|\d{2})\b", raw):
        day, month, year = int(match[1]), MONTHS.get(match[2].lower(), 0), int(match[3])
    elif match := re.match(r"([A-Za-z]{3,9})[-/. ]*(\d{1,2})[-/., ]+(\d{4})", raw):
        month, day, year = MONTHS.get(match[1].lower(), 0), int(match[2]), int(match[3])
    else:
        raise problem
    rest = raw[match.end():].strip(" T,")
    try:
        day_part = date(year + 2000 if year < 100 else year, month, day)
    except ValueError:
        raise problem from None
    return datetime.combine(day_part, parse_clock(rest) if rest else time())


def parse_clock(value: Any) -> time:
    if isinstance(value, datetime):
        return value.time()
    if isinstance(value, time):
        return value.replace(tzinfo=None)
    if isinstance(value, float) and 0 <= value < 1:
        return (datetime.min + timedelta(days=value)).time()
    raw = text(value)
    match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?\s*([AaPp]\.?[Mm]\.?)?(?:Z|[+-]\d{2}:?\d{2})?", raw)
    if match:
        hour = int(match[1])
        if match[4] and 1 <= hour <= 12:
            hour = hour % 12 + (12 if match[4][0] in "Pp" else 0)
        try:
            return time(hour, int(match[2]), int(match[3] or 0))
        except ValueError:
            pass
    raise RowProblem(f"time '{shown(raw)}' is not a time")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def work_out_amounts(
    quantity: Decimal | None, price: Decimal | None, total: Decimal | None, discount: Decimal | None,
) -> tuple[Decimal, Decimal, Decimal]:
    """(quantity, unit price, discount) whose net amount is exactly what the customer paid.

    The warehouse stores whole cents. When a price does not divide evenly (3 for $1.00) it is
    rounded up and the extra cents become a discount, so revenue still adds up to the cent.
    """
    if quantity is None:
        raise RowProblem("quantity is empty")
    if quantity < 0 or (total is not None and total < 0):
        raise RowProblem("this looks like a refund (negative amount); give the original sale the status "
                         "'returned' instead")
    if quantity == 0:
        raise RowProblem("quantity is 0")
    if price is None and total is None:
        raise RowProblem("price and total are both empty")
    if price is not None and price < 0:
        raise RowProblem("price is negative")
    if discount is not None and discount < 0:
        raise RowProblem("discount is negative")
    exact = quantity.quantize(GRAM, rounding=ROUND_HALF_UP)
    if exact == 0:
        raise RowProblem(f"quantity {shown(quantity)} is too small")

    if price is not None:
        gross = money(quantity * price)
        net = gross - money(discount or Decimal(0))
        if net < 0:
            raise RowProblem(f"discount {shown(discount)} is more than the sale ({gross})")
        if total is not None and abs(net - total) > TOLERANCE:
            # Without a discount column, a lower total means a discount was given.
            if discount is None and total < net:
                net = money(total)
            elif discount is not None and abs(gross - total) <= TOLERANCE:
                pass  # the total column is before discount
            else:
                raise RowProblem(f"{shown(quantity)} x {shown(price)} does not match the total {shown(total)}")
    else:
        net = money(total)  # the total is what was paid, after any discount
        price = (net + (discount or 0)) / quantity

    stored_price = price.quantize(CENT, rounding=ROUND_CEILING)
    gross = money(exact * stored_price)
    while gross < net:  # the quantity was rounded down to grams
        stored_price += CENT
        gross = money(exact * stored_price)
    if max(stored_price, gross) > MAX_MONEY or exact > MAX_QUANTITY:
        raise RowProblem("the amount is too large to be a real sale")
    return exact, stored_price, gross - net


# --------------------------------------------------------------------------- #
# Building the extracts
# --------------------------------------------------------------------------- #
@dataclass
class Result:
    tables: dict[str, list[dict[str, Any]]]
    rejected: list[tuple[int, str, list[Any]]]  # row number, reason, original cells
    header: list[str]
    columns: dict[str, str]  # field -> the shop's own column name
    sheet: str
    warnings: list[str] = field(default_factory=list)
    rows_read: int = 0

    @property
    def revenue(self) -> Decimal:
        completed = {o["order_id"] for o in self.tables["orders"] if o["status"] == "completed"}
        return sum((money(i["quantity"] * i["unit_price"]) - i["discount_amount"]
                    for i in self.tables["order_items"] if i["order_id"] in completed), Decimal(0))


def slug(value: str) -> str:
    return re.sub(r"\W+", "_", value.casefold()).strip("_")


def build(
    sheets: Sequence[Sheet], shop: str, *, overrides: Mapping[str, str] | None = None, sheet_name: str | None = None,
    date_order: str | None = None, fill_down_dates: bool = False, currency: str = "USD", today: date | None = None,
) -> Result:
    today = today or date.today()
    sheet, header_at, columns, others = find_table(sheets, overrides or {}, sheet_name)
    header = [text(cell)[:KEPT] for cell in sheet.rows[header_at]]
    body = [(number, row) for number, row in enumerate(sheet.rows[header_at + 1:], start=header_at + 2)
            if any(text(cell) for cell in row)]
    result = Result({name: [] for name in OUTPUT_COLUMNS}, [], header,
                    {key: header[at] for key, at in columns.items()}, sheet.name, rows_read=len(body))
    warn = result.warnings.append
    if others:
        warn(f"Only the sheet '{sheet.name}' was imported. These also look like sales: {', '.join(others)}.")

    def cell(row: Sequence[Any], key: str) -> Any:
        at = columns.get(key)
        return row[at] if at is not None and at < len(row) else None

    seen = {mark for _, row in body for key in ("unit_price", "total", "discount", "unit_cost")
            if (mark := currency_of(cell(row, key)))}
    if len(seen) > 1:
        raise ImportProblem(f"The file mixes currencies ({', '.join(sorted(seen))}). Import one currency at a time.")
    if seen and seen != {currency}:
        raise ImportProblem(f"The amounts are in {seen.pop()} but the import is set to {currency}. Use --currency.")

    if date_order is None:
        date_order, certain = detect_date_order(cell(row, "date") for _, row in body)
        if not certain:
            warn("Every date could be read as day/month or month/day. Day first was used; "
                 "check one date, and use --date-order mdy if it is wrong.")

    stores: dict[str, dict[str, Any]] = {}
    products: dict[str, dict[str, Any]] = {}
    customers: dict[str, dict[str, Any]] = {}
    orders: dict[Any, dict[str, Any]] = {}
    costs: dict[str, set[Decimal]] = {}
    lines_seen: Counter[tuple[Any, ...]] = Counter()
    last_date: Any = None
    mixed_receipts: set[str] = set()

    for number, row in body:
        try:
            when_cell, name = cell(row, "date"), text(cell(row, "product"))
            if text(when_cell):
                last_date = when_cell
            elif re.match(r"(grand |sub ?)?total|wadar", (name or next(t for c in row if (t := text(c)))).casefold()):
                raise RowProblem("looks like a total line, not a sale")
            elif fill_down_dates and last_date is not None:
                when_cell = last_date
            when = parse_when(when_cell, cell(row, "time"), date_order, today)
            code = text(cell(row, "sku")).upper()
            if not name and not code:
                raise RowProblem("product is empty")
            quantity, price, discount = work_out_amounts(
                parse_number(cell(row, "quantity"), "quantity"), parse_number(cell(row, "unit_price"), "price"),
                parse_number(cell(row, "total"), "total"), parse_number(cell(row, "discount"), "discount"))
            cost = parse_number(cell(row, "unit_cost"), "cost")
            if cost is not None and not 0 <= cost <= MAX_MONEY:
                raise RowProblem("cost is negative or too large")
            status_text = simplify(cell(row, "status"))
            status = STATUS_NAMES.get(status_text) if status_text else "completed"
            if status is None:
                raise RowProblem(f"status '{shown(cell(row, 'status'))}' is not known; use completed, cancelled or returned")
        except RowProblem as problem:
            result.rejected.append((number, str(problem), list(row)))
            continue
        except InvalidOperation:  # more digits than Decimal can round
            result.rejected.append((number, "the amount is too large to be a real sale", list(row)))
            continue

        store_name = text(cell(row, "store")) or shop
        store = stores.setdefault(store_name.casefold(), {
            "store_id": len(stores) + 1, "store_name": store_name, "store_type": "Shop"})

        product_key = f"code {code}" if code else f"name {name.casefold()}"
        product = products.setdefault(product_key, {
            "product_id": len(products) + 1, "sku": code or f"AUTO-{len(products) + 1:05d}",
            "category": "Uncategorised", "is_active": "true", "_when": datetime.min, "_cost_when": datetime.min})
        product["product_name"] = name or product.get("product_name") or code
        if category := text(cell(row, "category")):
            product["category"] = category
        if when >= product["_when"]:
            product.update(unit_price=price, _when=when)
        if cost is not None:
            costs.setdefault(product_key, set()).add(money(cost))
            if when >= product["_cost_when"]:
                product.update(unit_cost=money(cost), _cost_when=when)

        customer_id = None
        phone, email, person = (text(cell(row, key)) for key in ("phone", "email", "customer"))
        digits = re.sub(r"\D", "", phone)
        if simplify(person) in ("walk in", "walkin", "walk in customer", "cash customer"):
            person = ""
        if digits or email or person:
            key = f"phone {digits[-9:]}" if digits else f"email {email.casefold()}" if email else f"name {person.casefold()}"
            customer = customers.setdefault(key, {"customer_id": len(customers) + 1, "signup_date": when.date()})
            customer_id = customer["customer_id"]
            customer["signup_date"] = min(customer["signup_date"], when.date())
            if person and "first_name" not in customer:
                customer["first_name"], _, customer["last_name"] = person.partition(" ")
            customer.setdefault("phone", phone) or customer.update(phone=phone)
            customer.setdefault("email", email) or customer.update(email=email)

        receipt = text(cell(row, "receipt"))
        payment = simplify(cell(row, "payment"))
        order_key = (store["store_id"], when.date(), receipt.casefold()) if receipt else ("row", number)
        details = {
            "customer_id": customer_id,
            "channel": slug(text(cell(row, "channel"))) or None,
            "payment_method": PAYMENT_NAMES.get(payment, slug(payment)) or None,
            "status": status if status_text else None,
        }
        order = orders.setdefault(order_key, {
            "order_id": len(orders) + 1, "store_id": store["store_id"], "order_ts": when, **details})
        for key, value in details.items():
            if order[key] is None:
                order[key] = value
            elif value is not None and value != order[key]:
                mixed_receipts.add(receipt)

        if receipt:
            lines_seen[(order["order_id"], product["product_id"], quantity, price, discount)] += 1
        result.tables["order_items"].append({
            "order_item_id": len(result.tables["order_items"]) + 1, "order_id": order["order_id"],
            "product_id": product["product_id"], "quantity": quantity, "unit_price": price, "discount_amount": discount})

    for order in orders.values():
        order["channel"] = order["channel"] or "in_store"
        order["payment_method"] = order["payment_method"] or "not_recorded"
        order["status"] = order["status"] or "completed"
        order["order_ts"] = order["updated_at"] = order["order_ts"].isoformat()
    for customer in customers.values():
        customer.setdefault("first_name", "Customer")
    result.tables.update(stores=list(stores.values()), products=list(products.values()),
                         customers=list(customers.values()), orders=list(orders.values()))

    repeated = sum(times - 1 for times in lines_seen.values())
    if repeated:
        warn(f"{repeated} line(s) repeat another line on the same receipt. They were kept; check they are not copies.")
    if mixed_receipts:
        warn(f"{len(mixed_receipts)} receipt(s) have lines that disagree on customer, payment, channel or status, for example "
             f"'{shown(sorted(mixed_receipts)[0])}'. The first value was used for the whole receipt.")
    if changed := sum(len(values) > 1 for values in costs.values()):
        warn(f"{changed} product(s) have more than one cost. The latest was used for every sale, so past margins are approximate.")
    if products and (unknown := sum("unit_cost" not in product for product in products.values())):
        warn(f"{unknown} of {len(products)} products have no cost, so they have no margin.")
    if "receipt" not in columns:
        warn("There is no receipt number, so every row counts as its own order.")
    return result


# --------------------------------------------------------------------------- #
# Writing
# --------------------------------------------------------------------------- #
def safe_cell(value: Any) -> str:
    """Text that a spreadsheet shows as text, never runs as a formula."""
    shown = text(value)
    return f"'{shown}" if shown[:1] in ("=", "+", "-", "@") else shown


def write_extracts(result: Result, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, fields in OUTPUT_COLUMNS.items():
        with (folder / f"{name}.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fields, extrasaction="ignore", restval="")
            writer.writeheader()
            writer.writerows(result.tables[name])


def write_rejected(result: Result, path: Path) -> None:
    if not result.rejected:
        path.unlink(missing_ok=True)  # left over from an earlier attempt
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:  # the BOM makes Excel read UTF-8
        writer = csv.writer(handle)
        writer.writerow(["row", "problem", *map(safe_cell, result.header)])
        for number, reason, cells in result.rejected:
            writer.writerow([number, *(safe_cell(value)[:KEPT] for value in (reason, *cells))])


def summary(result: Result, shop: str, currency: str) -> dict[str, Any]:
    days = sorted(order["order_ts"][:10] for order in result.tables["orders"])
    return {
        "shop": shop,
        "currency": currency,
        "sheet": result.sheet,
        "columns_used": result.columns,
        "columns_ignored": [name for name in result.header if name and name not in result.columns.values()],
        "rows_read": result.rows_read,
        "rows_imported": len(result.tables["order_items"]),
        "rows_rejected": len(result.rejected),
        "first_sale": days[0] if days else None,
        "last_sale": days[-1] if days else None,
        "orders": len(result.tables["orders"]),
        "products": len(result.tables["products"]),
        "customers": len(result.tables["customers"]),
        "stores": len(result.tables["stores"]),
        "revenue": str(result.revenue),
        "warnings": result.warnings,
    }


def describe(report: Mapping[str, Any], result: Result, rejected_path: Path) -> str:
    lines = [
        f"{report['shop']}: read {report['rows_read']} rows from '{report['sheet']}'.",
        "Columns: " + ", ".join(f"{key} = '{name}'" for key, name in report["columns_used"].items()),
        f"Usable: {report['rows_imported']} rows, {report['orders']} orders, {report['products']} products, "
        f"{report['first_sale']} to {report['last_sale']}, revenue {Decimal(report['revenue']):,.2f} {report['currency']}.",
    ]
    if report["columns_ignored"]:
        lines.append("Not used: " + ", ".join(report["columns_ignored"]))
    lines += [f"Note: {warning}" for warning in report["warnings"]]
    if result.rejected:
        lines.append(f"\n{len(result.rejected)} row(s) need fixing:")
        lines += [f"  row {number}: {reason}" for number, reason, _ in result.rejected[:10]]
        if len(result.rejected) > 10:
            lines.append(f"  and {len(result.rejected) - 10} more")
        lines.append(f"The full list is in {rejected_path}")
    return "\n".join(lines)


def run(args: argparse.Namespace) -> int:
    """Import one file as described by the parsed command line; returns the exit code."""
    rejected_path = args.out / "rejected_rows.csv"
    try:
        result = build(read_file(args.file, args.limit_size), args.shop, overrides=dict(args.map), sheet_name=args.sheet,
                       date_order=args.date_order, fill_down_dates=args.fill_down_dates, currency=args.currency)
    except (ImportProblem, MemoryError) as problem:
        if isinstance(problem, MemoryError):
            problem = too_large("it is too big when unpacked")
        print(f"Import stopped: {problem}", file=sys.stderr)
        return 1
    report = summary(result, args.shop, args.currency)
    write_rejected(result, rejected_path)
    (args.out).mkdir(parents=True, exist_ok=True)
    (args.out / "import_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(describe(report, result, rejected_path))
    if not result.tables["order_items"]:
        print("Import stopped: no usable sales were found.", file=sys.stderr)
        return 1
    if result.rejected and not args.skip_bad_rows:
        print("\nNothing was imported. Fix these rows and try again, or add --skip-bad-rows to leave them out.",
              file=sys.stderr)
        return 2
    write_extracts(result, args.out / "extracts")
    return 0


# --------------------------------------------------------------------------- #
# Command line
# --------------------------------------------------------------------------- #
def column_choice(value: str) -> tuple[str, str]:
    key, _, name = value.partition("=")
    if key not in SYNONYMS or not name:
        raise argparse.ArgumentTypeError(f"use FIELD=\"Column name\", where FIELD is one of {', '.join(SYNONYMS)}")
    return key, name


def currency_code(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z]{3,4}", value):
        raise argparse.ArgumentTypeError("use a currency code such as USD or SLSH")
    return value.upper()


def add_import_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("file", type=Path, help="the shop's sales file (.xlsx or .csv)")
    parser.add_argument("--shop", required=True, help="the shop's name")
    parser.add_argument("--currency", type=currency_code, default="USD", help="currency of the amounts (default: USD)")
    parser.add_argument("--sheet", help="Excel sheet to read (default: the first that looks like sales)")
    parser.add_argument("--map", type=column_choice, action="append", default=[], metavar='FIELD="Column"',
                        help='name a column yourself, for example --map product="Item sold" (repeatable)')
    parser.add_argument("--date-order", choices=("dmy", "mdy"), help="how to read 03/04/2025 (default: worked out from the file)")
    parser.add_argument("--fill-down-dates", action="store_true", help="an empty date means the same day as the row above")
    parser.add_argument("--skip-bad-rows", action="store_true", help="import the good rows and leave the rest out")
    parser.add_argument("--limit-size", action="store_true",
                        help="refuse a file that is unreasonably large when opened; the web app sets it")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Turn a shop's sales file into the extracts the warehouse loads.")
    add_import_arguments(parser)
    parser.add_argument("--out", type=Path, required=True, help="folder for the extracts and the report")
    return run(parser.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
