"""Somali for the pages, the importer's messages and the dashboard."""

import ast
import json
import re
from html.parser import HTMLParser

import polib
import pytest
from accounts.models import User
from core import importer_text
from core.importer_text import localise
from core.management.commands import check_translations as check
from django.conf import settings
from django.core.management import CommandError, call_command
from django.template import Context, Template
from django.utils import timezone, translation

DASHBOARD = settings.REPO / "dashboard"
IMPORTER = settings.REPO / "pipeline" / "import_shop.py"


@pytest.fixture
def somali():
    with translation.override("so"):
        yield


# ------------------------------------------------------------------ django.po
def test_every_text_is_translated():
    missing = check.missing_texts(polib.pofile(str(check.PO_FILE)), check.used_texts())
    assert not missing, "\n" + "\n".join(map(str, missing))


def test_translations_keep_their_placeholders():
    assert check.mistakes(polib.pofile(str(check.PO_FILE))) == []


def test_compiled_file_matches():
    assert check.is_compiled(), "run: python manage.py check_translations --compile"


def test_checker_reads_python_and_templates():
    assert check.from_python(
        "from django.utils.translation import gettext_lazy as say, ngettext\n"
        "say('one' ' two'); ngettext('%d row', '%d rows', n); pgettext('menu', 'Open'); say(name)"
    ) == [(None, "one two", ""), (None, "%d row", "%d rows"), ("menu", "Open", "")]
    assert check.from_template(
        "{% load i18n %}{% translate \"It's here\" %}{{ _('Now') }}"
        "{% blocktranslate trimmed with name=shop.name %}\n  Hello\n  {{ name }}\n{% endblocktranslate %}"
        "{% blocktranslate count n=rows|length %}{{ n }} row{% plural %}{{ n }} rows{% endblocktranslate %}"
    ) == [(None, "It's here", ""), (None, "Now", ""), (None, "Hello %(name)s", ""), (None, "%(n)s row", "%(n)s rows")]


def test_checker_reports_what_is_wrong(tmp_path, monkeypatch, capsys):
    po = polib.POFile()
    po.append(polib.POEntry(msgid="Hello %(name)s", msgstr="Salaan"))
    po.append(polib.POEntry(msgid="Sign in", msgstr=""))
    assert len(check.mistakes(po)) == 1
    assert [entry.msgid for entry in check.missing_texts(po, {(None, "Sign in", ""): {"a.html"}})] == ["Sign in"]

    po.pop(0)
    po.save(str(tmp_path / "django.po"))
    monkeypatch.setattr(check, "PO_FILE", tmp_path / "django.po")
    with pytest.raises(CommandError, match="no Somali translation"):
        call_command("check_translations", "--compile")
    assert 'msgid "Sign in"' in capsys.readouterr().out
    assert check.is_compiled(tmp_path / "django.po")


# ------------------------------------------------------------------ pages
def test_switching_language_translates_the_page(client, db):
    page = client.post("/i18n/setlang/", {"language": "so", "next": "/"}, follow=True).content.decode()
    assert '<html lang="so">' in page
    assert "Ogow sida dukaankaagu u socdo" in page and "Know how your shop" not in page


def test_browser_language_is_used_until_one_is_chosen(client, db):
    assert '<html lang="so">' in client.get("/", headers={"accept-language": "so"}).content.decode()
    assert '<html lang="en">' in client.get("/").content.decode()


def test_sign_in_errors_are_in_somali(client, db):
    page = client.post("/account/login/", {"username": "", "password": ""}, headers={"accept-language": "so"}).content.decode()
    assert "Meeshan waa in la buuxiyaa." in page and "This field" not in page
    page = client.post("/account/login/", {"username": "a@example.com", "password": "wrong"},
                       headers={"accept-language": "so"}).content.decode()
    assert "Iimaylka ama furaha sirta ah ayaa khalad ah." in page and "not right" not in page


def test_password_rules_are_in_somali(somali, db):
    from django.contrib.auth.password_validation import password_validators_help_texts, validate_password
    from django.core.exceptions import ValidationError

    with pytest.raises(ValidationError) as error:
        validate_password("1234", User(email="a@example.com"))
    assert len(error.value.messages) == 3
    for text in [*error.value.messages, *password_validators_help_texts()]:
        assert "furah" in text.lower() and "password" not in text.lower()


def test_dates_are_in_somali(somali):
    day = timezone.datetime(2026, 3, 5)
    assert Template("{{ day|date:'j F Y' }} {{ day|date:'N' }}").render(Context({"day": day})) == "5 Maarso 2026 Mar"


def test_missing_page_has_the_layout(client, make_shop):
    _, user = make_shop()
    client.force_login(user)
    response = client.get("/nothing-here/")
    assert response.status_code == 404 and 'class="topbar"' in response.content.decode()


def test_pages_are_ready_for_a_strict_content_policy(client, make_shop):
    """Nothing inline and nothing from another site."""
    shop, user = make_shop()
    pages = [client.get("/"), client.get("/account/login/")]
    client.force_login(user)
    pages += [client.get(path) for path in ("/shops/", f"/shops/{shop.id}/", f"/shops/{shop.id}/uploads/", "/nothing-here/")]
    for page in pages:
        assert not re.search(r"<style|\sstyle=|<script(?![^>]*\ssrc=)|\son\w+=|(?:src|href)=\"(?:https?:)?//", page.content.decode())
    css = (settings.BASE_DIR / "core/static/core/app.css").read_text(encoding="utf-8")
    assert "url(" not in css and "@import" not in css


def test_colours_match_the_dashboard():
    def tokens(path):
        return re.findall(r"^\s*(--[\w-]+: [^;]+);", path.read_text(encoding="utf-8"), re.MULTILINE)
    assert tokens(settings.BASE_DIR / "core/static/core/app.css") == tokens(DASHBOARD / "styles.css")


# ------------------------------------------------------------------ importer messages
VALUE = "Qalin & 'buug' 7"


def importer_messages() -> set[str]:
    """Every message import_shop.py can show, with VALUE where it inserts one."""
    def texts(node):
        if isinstance(node, ast.IfExp):
            yield from texts(node.body)
            yield from texts(node.orelse)
        elif isinstance(node, ast.Constant):
            yield node.value
        elif isinstance(node, ast.JoinedStr):
            yield "".join(part.value if isinstance(part, ast.Constant) else
                          "quantity" if getattr(part.value, "id", "") == "label" else VALUE for part in node.values)
        else:
            raise AssertionError(f"import_shop.py line {node.lineno}: this message is built in a way the test cannot read")

    found = set()
    for node in ast.walk(ast.parse(IMPORTER.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Call):
            continue
        to_stderr = any(keyword.arg == "file" for keyword in node.keywords)
        if getattr(node.func, "id", "") in ("RowProblem", "ImportProblem", "too_large", "warn") or (
                getattr(node.func, "id", "") == "print" and to_stderr):
            found.update(texts(node.args[0]))
    # The reason after this prefix is a message too; when it is a value, it is one of the others.
    reasons = {message.removeprefix("Import stopped: ") for message in found if message.startswith("Import stopped: ")}
    return found | reasons - {VALUE}


def test_every_importer_message_is_known(somali):
    messages = importer_messages()
    assert len(messages) >= 40
    for message in messages:
        shown = localise(message)
        assert shown != message, f"add this to core/importer_text.py: {message}"
        assert shown.count(VALUE) == message.count(VALUE), shown
        assert "--" not in shown


def test_no_importer_message_is_out_of_date():
    messages = importer_messages()
    for known, ours in importer_text.PATTERNS:
        assert any(known.fullmatch(message.strip()) for message in messages), f"import_shop.py no longer says: {ours}"


def test_importer_values_and_words(somali):
    assert localise("quantity '3 kiish' is not a number") == "tirada: '3 kiish' maaha tiro"
    assert localise("Import stopped: no usable sales were found.") == "Soo gelintii way joogsatay: lama helin iib la isticmaali karo."
    assert "tiirka: taariikhda, qiimaha ama wadarta." in localise(
        "Could not find a column for: date, price or total. The file needs a heading row with a date, product, quantity, "
        "and a price or total. If yours have other names, point to them, for example --map product=\"Item sold\".")
    assert "100%" in localise("date '100%' is not a date")


def test_unknown_messages_and_english_are_unchanged():
    with translation.override("so"):
        assert localise("Something new happened") == "Something new happened"
    with translation.override("en"):
        assert localise("date '31/02/2026' is not a date") == "date '31/02/2026' is not a date"


def test_importer_text_is_escaped_in_pages(somali):
    page = Template("{% load importer %}{{ message|importer_text }}").render(Context({"message": "date '<b>x</b>' is not a date"}))
    assert page == "&#x27;&lt;b&gt;x&lt;/b&gt;&#x27; maaha taariikh sax ah"


# ------------------------------------------------------------------ dashboard
STRING = r'"(?:\\.|[^"\\])*"'


def dashboard_texts() -> tuple[dict[str, str], str]:
    """The Somali list in app.js, and the rest of the code."""
    code = (DASHBOARD / "app.js").read_text(encoding="utf-8")
    start = code.index("const SOMALI = {")
    end = code.index("\n  };", start)
    pairs = re.findall(rf"({STRING}):\s+({STRING}),", code[start:end])
    assert len(pairs) == len({key for key, _ in pairs}), "a text is listed twice"
    return {json.loads(key): json.loads(value) for key, value in pairs}, code[:start] + code[end:]


def used_in_dashboard(code: str) -> set[str]:
    used = {"Uncategorised", "Shop"}
    for call in re.findall(rf'(?<![\w.])t\(((?:[^()"{{]|{STRING})*)', code):
        used.update(map(json.loads, re.findall(STRING, re.sub(rf"=== {STRING}", "", call))))
    for names in re.findall(r"(?:PAYMENT|CHANNEL)_NAMES = \{(.*)\};", code):
        used.update(map(json.loads, re.findall(rf": ({STRING})", names)))

    class Page(HTMLParser):
        inside = ""

        def handle_starttag(self, tag, attrs):
            self.inside = tag
            used.update(value for name, value in attrs if name == "aria-label")

        def handle_data(self, data):
            text = " ".join(data.split())
            if self.inside not in ("script", "style") and re.search(r"[A-Za-z]{2}", text):
                used.add(text)

    Page().feed((DASHBOARD / "index.html").read_text(encoding="utf-8"))
    return used - {"Dukaan Retail", "2025 vs 2024"}  # the demo's name; replaced as soon as the data is read


def test_dashboard_allows_a_strict_content_policy():
    """web/shops/dashboard.py serves it with one: no style="..." in the page, and Chart.js only as we know it."""
    page = (DASHBOARD / "index.html").read_text(encoding="utf-8")
    assert " style=" not in page
    chart = re.search(r'<script src="https://cdnjs[^>]*>', page)[0]
    assert 'integrity="sha512-' in chart and 'crossorigin="anonymous"' in chart


def test_dashboard_is_fully_translated():
    somali, code = dashboard_texts()
    used = used_in_dashboard(code)
    assert used - somali.keys() == set(), "no Somali in app.js"
    assert somali.keys() - used == set(), "no longer used"
    for english, text in somali.items():
        assert sorted(re.findall(r"\{\w+\}", english)) == sorted(re.findall(r"\{\w+\}", text)), english
    untranslated = re.findall(r'\b(?:text|label|title|foot|detail|sub): (?:"[^"]*[A-Za-z]{3}|`[^`$]*[A-Za-z]{3}).*', code)
    assert untranslated == [], "wrap these in t()"


def test_the_dashboard_opens_in_the_reader_language(client, make_shop):
    shop, owner = make_shop()
    (shop.site / "data").mkdir(parents=True)
    (shop.site / "data" / "meta.json").write_text("{}", encoding="utf-8")
    client.force_login(owner)
    client.post("/i18n/setlang/", {"language": "so"})
    assert f"/shops/{shop.id}/dashboard/?lang=so".encode() in client.get(f"/shops/{shop.id}/").content


def test_somali_dates_put_the_day_first():
    from datetime import date

    from django.utils import formats, translation
    with translation.override("so"):
        assert formats.date_format(date(2026, 12, 27), "DATE_FORMAT").startswith("27 ")
