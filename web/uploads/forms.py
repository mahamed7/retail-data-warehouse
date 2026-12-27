import zipfile

from django import forms
from django.conf import settings
from django.utils.translation import gettext_lazy as _

NOT_READABLE = _("This is not a file we can read. Open it in Excel and save it as .xlsx or .csv.")
OLD_EXCEL = _("This is an old Excel file, or one protected with a password. "
              "Open it in Excel, remove the password, and save it as .xlsx or .csv.")


def too_big_message() -> str:
    return _("The file is too big. The limit is %(size)s MB.") % {"size": settings.MAX_UPLOAD_BYTES // 1024**2}


class UploadForm(forms.Form):
    file = forms.FileField(label=_("Your sales file"), help_text=_("Excel (.xlsx) or .csv"),
                           widget=forms.ClearableFileInput(attrs={"accept": ".xlsx,.csv"}))
    date_order = forms.ChoiceField(
        label=_("How are dates written in the file?"), required=False,
        choices=[("", _("Work it out from the file")), ("dmy", _("Day first, like 31/12/2025")),
                 ("mdy", _("Month first, like 12/31/2025"))])
    fill_down_dates = forms.BooleanField(
        label=_("Where the date is empty, it is the same as the row above"), required=False)

    def clean_file(self):
        """Refuse early what the importer cannot read, by what is inside and not only by the name."""
        file = self.cleaned_data["file"]
        if file.size > settings.MAX_UPLOAD_BYTES:
            raise forms.ValidationError(too_big_message())
        name = file.name.lower()
        file.seek(0)
        start = file.read(8)
        if name.endswith(".xls") or start == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
            raise forms.ValidationError(OLD_EXCEL)
        readable = is_xlsx(file) if name.endswith(".xlsx") else name.endswith(".csv") and is_text(file)
        file.seek(0)
        if not readable:
            raise forms.ValidationError(NOT_READABLE)
        return file

    def import_options(self) -> dict:
        return {key: self.cleaned_data[key] for key in ("date_order", "fill_down_dates") if self.cleaned_data[key]}


def is_xlsx(file) -> bool:
    try:
        with zipfile.ZipFile(file) as archive:
            names = archive.namelist()
            return "[Content_Types].xml" in names and any(name.startswith("xl/") for name in names)
    except Exception:  # a damaged zip can fail in many ways
        return False


def is_text(file) -> bool:
    file.seek(0)
    start = file.read(4)
    if start.startswith((b"\xff\xfe", b"\xfe\xff")):  # Excel's "Unicode text"
        return True
    file.seek(0)
    return not start.startswith((b"PK\x03\x04", b"%PDF")) and not any(b"\0" in chunk for chunk in file.chunks())
