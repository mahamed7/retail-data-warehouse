"""Check that every text in the web app has a Somali translation.

    python manage.py check_translations             list what is missing, ready to paste into django.po
    python manage.py check_translations --compile   also write django.mo, which is what Django reads

Works without GNU gettext, which Django's own makemessages and compilemessages need.
"""

import ast
import re
from pathlib import Path

import polib
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils.translation.template import templatize

PO_FILE = settings.BASE_DIR / "locale" / "so" / "LC_MESSAGES" / "django.po"

# How many of the first arguments are (context, singular, plural).
CALLS = {
    "gettext": (0, 1, 0), "ngettext": (0, 1, 1), "pgettext": (1, 1, 0), "npgettext": (1, 1, 1),
    "gettext_noop": (0, 1, 0), "_": (0, 1, 0),
}
CALLS |= {f"{name}_lazy": shape for name, shape in CALLS.items() if name.endswith("gettext")}
# What must be the same in the translation: %(name)s, %s, {name} and HTML tags.
KEEP = re.compile(r"%\(\w+\)[a-z]|%[a-z%]|\{\w*\}|<[^<>]+>")


def from_python(source: str) -> list[tuple[str | None, str, str]]:
    """(context, text, plural) of every gettext call, whatever name it was imported under."""
    tree = ast.parse(source)
    calls = dict(CALLS)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "django.utils.translation":
            calls.update({name.asname or name.name: CALLS[name.name] for name in node.names if name.name in CALLS})
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        shape = calls.get(getattr(node.func, "id", getattr(node.func, "attr", None)))
        if shape is None:
            continue
        texts = [arg.value if isinstance(arg, ast.Constant) else None for arg in node.args[:sum(shape)]]
        if all(isinstance(text, str) for text in texts) and len(texts) == sum(shape):
            has_context, _, has_plural = shape
            found.append((texts[0] if has_context else None, texts[has_context], texts[-1] if has_plural else ""))
    return found


def from_template(source: str) -> list[tuple[str | None, str, str]]:
    calls = re.finditer(r"""\b(?:n?p?gettext|_)\((?:(?:u?(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|count)[,\s]*)+\)""",
                        templatize(source))
    return [message for call in calls for message in from_python(call[0])]


def used_texts(root: Path = settings.BASE_DIR) -> dict[tuple[str | None, str, str], set[str]]:
    """Every text to translate in the app's Python and templates -> the files using it."""
    used: dict[tuple[str | None, str, str], set[str]] = {}
    for path in sorted(root.rglob("*")):
        place = path.relative_to(root)
        if place.parts[0] == "tests" or "migrations" in place.parts:
            continue
        if path.suffix == ".py":
            texts = from_python(path.read_text(encoding="utf-8"))
        elif "templates" in place.parts and path.suffix in (".html", ".txt"):
            texts = from_template(path.read_text(encoding="utf-8"))
        else:
            continue
        for text in texts:
            used.setdefault(text, set()).add(place.as_posix())
    return used


def missing_texts(po: polib.POFile, used: dict[tuple[str | None, str, str], set[str]]) -> list[polib.POEntry]:
    """Entries to add to django.po (or to fill in there)."""
    done = {(entry.msgctxt, entry.msgid, entry.msgid_plural) for entry in po.translated_entries()}
    # A text with a plural also answers a plain gettext() for the same words.
    done |= {(context, text, "") for context, text, _ in done}
    return [
        polib.POEntry(msgctxt=context, msgid=text, msgid_plural=plural, comment=", ".join(sorted(files)),
                      msgstr_plural={0: "", 1: ""} if plural else {})
        for (context, text, plural), files in used.items() if (context, text, plural) not in done
    ]


def mistakes(po: polib.POFile) -> list[str]:
    """Translations that would lose a value, break the page's HTML or show the wrong text."""
    found = []
    for entry in po.translated_entries():
        if entry.msgid_plural:
            wanted = set(KEEP.findall(entry.msgid_plural))
            # "One day" may leave the number out.
            wrong = any(set(KEEP.findall(text)) - wanted for text in entry.msgstr_plural.values()) or (
                set(KEEP.findall(entry.msgstr_plural[1])) != wanted)
        else:
            wrong = sorted(KEEP.findall(entry.msgid)) != sorted(KEEP.findall(entry.msgstr))
        if wrong:
            found.append(f"The placeholders or tags differ: {entry.msgid!r}")
    seen = set()
    for entry in po:
        key = (entry.msgctxt, entry.msgid)
        if key in seen:
            found.append(f"Translated twice: {entry.msgid!r}")
        seen.add(key)
    return found


def contents(entries) -> dict[tuple[str | None, str], object]:
    return {(entry.msgctxt, entry.msgid): entry.msgstr_plural or entry.msgstr for entry in entries}


def is_compiled(po_file: Path = PO_FILE) -> bool:
    """Does django.mo hold exactly what django.po says?"""
    mo_file = po_file.with_suffix(".mo")
    return mo_file.is_file() and contents(polib.mofile(str(mo_file))) == contents(polib.pofile(str(po_file)).translated_entries())


class Command(BaseCommand):
    help = "List texts without a Somali translation; --compile writes django.mo."

    def add_arguments(self, parser):
        parser.add_argument("--compile", action="store_true", help="write django.mo from django.po")

    def handle(self, *args, **options):
        po = polib.pofile(str(PO_FILE))
        problems = mistakes(po)
        if options["compile"] and not problems:
            po.save_as_mofile(str(PO_FILE.with_suffix(".mo")))
            self.stdout.write(f"Wrote {PO_FILE.with_suffix('.mo')}")
        elif not is_compiled():
            problems.append("django.mo is out of date: run this again with --compile")
        missing = missing_texts(po, used_texts())
        for entry in missing:
            self.stdout.write(str(entry))
        if missing:
            problems.append(f"{len(missing)} texts have no Somali translation (listed above)")
        if problems:
            raise CommandError("\n".join(problems))
        self.stdout.write(self.style.SUCCESS("Every text has a Somali translation."))
