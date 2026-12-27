from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.utils.translation import gettext_lazy as _


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra):
        if not email:
            raise ValueError("An email address is required.")
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra):
        return self.create_user(email, password, is_staff=True, is_superuser=True, **extra)

    def get_by_natural_key(self, email):
        return self.get(email=email.strip().lower())


class User(AbstractUser):
    """A person, signed in by email. What they may see is decided by shops.Membership only."""

    username = None
    email = models.EmailField(_("email address"), unique=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []
    objects = UserManager()

    def save(self, *args, **kwargs):
        self.email = self.email.strip().lower()  # one account however the address is typed
        super().save(*args, **kwargs)


class Attempt(models.Model):
    """A recent sign-in try or requested email, kept for an hour at most. See throttle.py."""

    class Kind(models.TextChoices):
        SIGN_IN = "sign_in"
        DEVICE = "device"  # a sign-in on a device the person has used before
        SIGN_UP = "sign_up"
        RESET = "reset"

    kind = models.CharField(max_length=10, choices=Kind.choices)
    email_key = models.CharField(max_length=64, db_index=True)  # a fingerprint of the email, or of the device
    address = models.CharField(max_length=50, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
