"""Why a file could not be used, in words for the shop. The importer's own messages name command-line options."""

import re

from django.utils.translation import gettext_lazy as _

OURS = "ours"
TOO_SLOW = "too_slow"

REASONS = {
    OURS: _("Something went wrong on our side, not in your file. Your dashboard was not updated. "
            "Please try again later."),
    TOO_SLOW: _("Reading this file took too long, so we stopped. Try a smaller file, or one sheet at a time."),
    "columns": _("We could not find a column for: %(detail)s. The file needs a row of headings with a date, a product, "
                 "a quantity, and a price or a total. Rename the headings in your file and upload it again."),
    "date_mix": _("Some dates are written day first and others month first. Write them all the same way, or choose "
                  "how your dates are written when you upload the file."),
    "currency_mix": _("The file has amounts in more than one currency (%(detail)s). Upload one currency at a time."),
    "currency": _("The amounts in the file are in %(detail)s, but this is not the currency set for your shop."),
    "too_large": _("The file is too large when opened. Delete empty rows and columns after your sales, "
                   "or remove sheets you do not need."),
    "unreadable": _("The file could not be opened. It may be damaged or protected with a password. "
                    "Open it on your computer, save it again as .xlsx or .csv, and upload it."),
    "no_sales": _("We found no sales we could use in this file."),
}
FIELDS = {"date": _("date"), "product": _("product"), "quantity": _("quantity"), "price or total": _("price or total")}

# The start of what pipeline/import_shop.py prints after "Import stopped: ".
PATTERNS = (
    ("columns", r"Could not find a column for: ([^.]+)\."),
    ("date_mix", r"The dates mix "),
    ("currency_mix", r"The file mixes currencies \(([^)]+)\)"),
    ("currency", r"The amounts are in (\w+) but"),
    ("too_large", r"The file is too large"),
    ("unreadable", r"(?:Excel|The CSV file) could not be read|This file contains instructions"),
    ("no_sales", r"no usable sales were found"),
)


def find_reason(output: str) -> tuple[str, str]:
    """(key, detail) from the importer's output. Anything we do not recognise is our problem, not the shop's."""
    for line in output.splitlines():
        if line.startswith("Import stopped: "):
            for key, pattern in PATTERNS:
                if match := re.match(pattern, line.removeprefix("Import stopped: ")):
                    return key, (match[1] if match.lastindex else "")[:255]
    return OURS, ""


def explain(key: str, detail: str) -> str:
    if key == "columns":
        detail = ", ".join(str(FIELDS.get(name, name)) for name in detail.split(", "))
    return str(REASONS.get(key, REASONS[OURS])) % {"detail": detail}
