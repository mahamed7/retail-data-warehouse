"""The importer (pipeline/import_shop.py) explains problems in English; show them in the reader's language."""

import re

from django.utils.translation import gettext
from django.utils.translation import gettext_noop as _

# The importer's sentences, with %(name)s where it puts a value. A pair is (its words, ours): there the
# importer names a command-line option, which means nothing to someone using the web app.
MESSAGES = (
    # One row cannot be used
    _("%(label)s '%(value)s' is not a number"),
    _("date is empty"),
    _("date '%(value)s' is not a date"),
    _("date %(day)s is in the future"),
    _("date %(day)s is before %(year)s"),
    _("time '%(value)s' is not a time"),
    _("product is empty"),
    _("quantity is empty"),
    _("quantity is 0"),
    _("quantity %(quantity)s is too small"),
    _("price is negative"),
    _("price and total are both empty"),
    _("discount is negative"),
    _("discount %(discount)s is more than the sale (%(sale)s)"),
    _("%(quantity)s x %(price)s does not match the total %(total)s"),
    _("cost is negative or too large"),
    _("the amount is too large to be a real sale"),
    _("looks like a total line, not a sale"),
    _("this looks like a refund (negative amount); give the original sale the status 'returned' instead"),
    _("status '%(status)s' is not known; use completed, cancelled or returned"),
    # The whole file cannot be used
    _("Import stopped: %(reason)s"),
    _("no usable sales were found."),
    ("Nothing was imported. Fix these rows and try again, or add --skip-bad-rows to leave them out.",
     _("Nothing was imported. Fix these rows and try again, or choose to leave them out.")),
    _("The file %(file)s does not exist."),
    _("This is an old Excel file (.xls). Open it in Excel and save it as .xlsx or CSV."),
    _("Files ending in '%(ending)s' are not supported. Save the file as .xlsx or .csv."),
    _("Excel could not be read (%(error)s). Is it password protected or damaged?"),
    _("The CSV file could not be read (%(error)s). Is it damaged?"),
    _("The file is too large: %(reason)s. Delete empty rows and columns, or split it."),
    _("it has more than %(rows)s rows"),
    _("it is too big when unpacked"),
    _("it has too much text"),
    _("the sheet '%(sheet)s' has %(rows)s rows and %(columns)s columns"),
    _("There is no sheet called '%(sheet)s'."),
    ("Could not find a column for: %(missing)s. The file needs a heading row with a date, product, quantity, "
     "and a price or total. If yours have other names, point to them, for example --map product=\"Item sold\".",
     _("Could not find a column for: %(missing)s. The file needs a heading row with a date, product, quantity, "
       "and a price or total. If yours have other names, change the headings in your file.")),
    _("No column is called '%(column)s' (chosen for %(field)s)."),
    ("The dates mix day/month/year (%(day_first)s rows) and month/day/year (%(month_first)s rows), so dates like "
     "03/04/2025 cannot be trusted. Use one style, or choose with --date-order dmy or mdy.",
     _("The dates mix day/month/year (%(day_first)s rows) and month/day/year (%(month_first)s rows), so dates like "
       "03/04/2025 cannot be trusted. Use one style in the file, or choose the date order when you upload it.")),
    _("The file mixes currencies (%(currencies)s). Import one currency at a time."),
    ("The amounts are in %(found)s but the import is set to %(currency)s. Use --currency.",
     _("The amounts are in %(found)s but this shop uses %(currency)s.")),
    # Warnings: imported, but worth checking
    _("Only the sheet '%(sheet)s' was imported. These also look like sales: %(others)s."),
    ("Every date could be read as day/month or month/day. Day first was used; check one date, "
     "and use --date-order mdy if it is wrong.",
     _("Every date could be read as day/month or month/day. Day first was used; check one date, "
       "and upload the file again with month first if it is wrong.")),
    _("%(count)s line(s) repeat another line on the same receipt. They were kept; check they are not copies."),
    _("%(count)s receipt(s) have lines that disagree on customer, payment, channel or status, for example "
      "'%(receipt)s'. The first value was used for the whole receipt."),
    _("%(count)s product(s) have more than one cost. The latest was used for every sale, "
      "so past margins are approximate."),
    _("%(count)s of %(products)s products have no cost, so they have no margin."),
    _("There is no receipt number, so every row counts as its own order."),
    _("This file contains instructions that Excel never writes. Open it in Excel, save it again as .xlsx and use the new file."),
)
# The importer's own words that it puts inside those sentences. Other values are the shop's and stay as they are.
WORDS = {_("date"), _("product"), _("quantity"), _("price"), _("total"), _("discount"), _("cost"), _("price or total")}


def pattern(template: str) -> re.Pattern[str]:
    parts = re.split(r"%\((\w+)\)s", template)  # text, name, text, name, ..., text
    return re.compile("".join(f"(?P<{part}>.+?)" if at % 2 else re.escape(part) for at, part in enumerate(parts)), re.DOTALL)


PATTERNS = [(pattern(pair[0]), pair[1]) for pair in ((m, m) if isinstance(m, str) else m for m in MESSAGES)]


def localise(message: str) -> str:
    """The importer's message in the active language; one we don't know comes back unchanged. Plain text, not HTML."""
    for known, ours in PATTERNS:
        if match := known.fullmatch(message.strip()):
            return gettext(ours) % {name: value_text(name, value) for name, value in match.groupdict().items()}
    return message


def value_text(name: str, value: str) -> str:
    if name == "reason":
        return localise(value)
    if name in ("label", "missing", "field"):
        return ", ".join(gettext(word) if word in WORDS else word for word in value.split(", "))
    return value
