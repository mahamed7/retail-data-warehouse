"""Settings for the tests: development mode, a throwaway database, fast password hashing."""

import os

os.environ["DUKAAN_DEBUG"] = "1"
os.environ.pop("DUKAAN_WEB_DATABASE", None)

from .settings import *  # noqa: E402, F403

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
