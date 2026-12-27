import uuid

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.utils.translation import gettext_lazy as _


class Shop(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(_("shop name"), max_length=100)
    currency = models.CharField(_("currency"), max_length=4, default="USD",
                                validators=[RegexValidator(r"^[A-Z]{3,4}\Z", _("Use a currency code such as USD or SLSH."))])
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, editable=False,
                                   related_name="+")  # for people.create_shop only; it gives no access
    members = models.ManyToManyField(settings.AUTH_USER_MODEL, through="Membership", related_name="shops")

    def __str__(self):
        return self.name

    @property
    def key(self) -> str:
        """Names the shop's folder and database. From the id, never the name: two shops may share a name."""
        return f"w_{self.id.hex}"

    @property
    def folder(self):
        return settings.SHOPS_DIR / self.key

    @property
    def site(self):
        """The private dashboard's files; exists after the first successful import."""
        return self.folder / "site"


class Membership(models.Model):
    class Role(models.TextChoices):
        OWNER = "owner", _("Owner")  # uploads, sees the dashboard, manages people
        STAFF = "staff", _("Staff")  # uploads and sees the dashboard

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    shop = models.ForeignKey(Shop, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(_("role"), max_length=10, choices=Role.choices, default=Role.STAFF)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "shop"], name="one_membership_per_person_and_shop")]


class Invitation(models.Model):
    """An offer to join, seen only by whoever signs in with this email. Nobody is added without saying yes."""

    shop = models.ForeignKey(Shop, on_delete=models.CASCADE, related_name="invitations")
    email = models.EmailField(_("email address"), db_index=True)
    role = models.CharField(_("role"), max_length=10, choices=Membership.Role.choices, default=Membership.Role.STAFF)
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["shop", "email"], name="one_invitation_per_email_and_shop")]
