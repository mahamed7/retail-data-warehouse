from datetime import date

from django.conf import settings
from django.contrib import messages
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from shops.access import get_shop

from .forms import UploadForm, too_big_message
from .imports import CannotQueue, enqueue, leave_rows_out
from .reasons import explain

LISTED = 20
REFRESH_SECONDS = 5


@never_cache
@require_GET
def upload_list(request, shop_id):
    shop = get_shop(request.user, shop_id)
    return render(request, "uploads/list.html", {"shop": shop, "uploads": shop.uploads.all()[:LISTED]})


@csrf_exempt  # only here: checking the token reads the whole body, and a huge one must be refused before that
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def upload_create(request, shop_id):
    shop = get_shop(request.user, shop_id)
    if int(request.META.get("CONTENT_LENGTH") or 0) > settings.MAX_UPLOAD_BYTES + 100_000:  # room for the other fields
        return render(request, "uploads/create.html", {"shop": shop, "form": UploadForm(), "too_big": too_big_message()},
                      status=413)
    return create_checked(request, shop)


@csrf_protect
def create_checked(request, shop):
    form = UploadForm()
    if request.method == "POST":
        form = UploadForm(request.POST, request.FILES)
        if form.is_valid():
            file = form.cleaned_data["file"]
            try:
                upload = enqueue(shop, request.user, file, file.name, form.import_options())
            except CannotQueue as full:
                form.add_error(None, _("%(count)s files are already waiting. Try again when they are finished.")
                               % {"count": full.waiting})
            else:
                return redirect("uploads:detail", shop.id, upload.id)
    return render(request, "uploads/create.html", {"shop": shop, "form": form})


@never_cache
@require_GET
def upload_detail(request, shop_id, upload_id):
    shop = get_shop(request.user, shop_id)
    upload = get_object_or_404(shop.uploads, id=upload_id)
    report = upload.report
    response = render(request, "uploads/detail.html", {
        "shop": shop,
        "upload": upload,
        "report": report,
        "first_sale": as_date(report.get("first_sale")),
        "last_sale": as_date(report.get("last_sale")),
        "problems_not_shown": max(0, report.get("rows_rejected", 0) - len(upload.problems)),
        "reason": explain(upload.reason, upload.reason_detail) if upload.status == upload.Status.FAILED else "",
        "replaced": upload.status == upload.Status.DONE and shop.uploads.filter(
            status=upload.Status.DONE, created_at__gt=upload.created_at).exists(),
    })
    if upload.is_active:
        response["Refresh"] = str(REFRESH_SECONDS)
    return response


@never_cache
@require_GET
def upload_rejected(request, shop_id, upload_id):
    """The importer wrote this file, with every cell made safe for spreadsheets (import_shop.safe_cell)."""
    shop = get_shop(request.user, shop_id)
    upload = get_object_or_404(shop.uploads, id=upload_id)
    try:
        handle = upload.rejected_file.open("rb")
    except (ValueError, FileNotFoundError):  # never had one, or deleted since
        raise Http404 from None
    return FileResponse(handle, as_attachment=True, filename="rows-to-fix.csv", content_type="text/csv; charset=utf-8")


@require_POST
def upload_continue(request, shop_id, upload_id):
    shop = get_shop(request.user, shop_id)
    upload = get_object_or_404(shop.uploads, id=upload_id)
    try:
        upload = leave_rows_out(upload, request.user)
    except CannotQueue:
        messages.error(request, _("This file cannot be continued now. Look at your newest file, or upload it again."))
    return redirect("uploads:detail", shop.id, upload.id)


def as_date(value):
    return date.fromisoformat(value) if value else None
