import uuid

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from shops.models import Shop


def stored_name(upload, filename):
    """Our own name, so nothing in the shop's file name reaches the disk."""
    suffix = ".xlsx" if filename.lower().endswith(".xlsx") else ".csv"
    return f"{upload.shop.key}/{upload.id.hex}{suffix}"


class Upload(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", _("Waiting")
        RUNNING = "running", _("Working on it")
        NEEDS_FIXING = "needs_fixing", _("Some rows need fixing")  # run_shop.py exit code 2
        FAILED = "failed", _("Could not be used")
        DONE = "done", _("Dashboard updated")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    shop = models.ForeignKey(Shop, on_delete=models.CASCADE, related_name="uploads")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    file = models.FileField(upload_to=stored_name)
    original_name = models.CharField(max_length=255)
    options = models.JSONField(default=dict, blank=True)  # skip_bad_rows, date_order, fill_down_dates
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED)
    report = models.JSONField(default=dict, blank=True)  # a copy of import_report.json
    problems = models.JSONField(default=list, blank=True)  # [{"row": 6, "problem": "..."}]
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
