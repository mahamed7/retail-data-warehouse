"""Settings for the shop web app. Safe by default: development mode must be asked for.

    DUKAAN_DEBUG=1              development on this computer
    DUKAAN_SECRET_KEY           required when DUKAAN_DEBUG is not set
    DUKAAN_ALLOWED_HOSTS        comma-separated host names, required outside development
    DUKAAN_WEB_DATABASE         PostgreSQL database for accounts and uploads (uses the PG* variables);
                                without it, a SQLite file in data/web/

Shop sales are never stored in this database. Each shop has its own, made by pipeline/run_shop.py.
"""

import os
from pathlib import Path

import django.conf.locale
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parents[1]
REPO = BASE_DIR.parent
WEB_DATA = REPO / "data" / "web"  # git-ignored: accounts database and uploaded files
SHOPS_DIR = REPO / "data" / "shops"  # git-ignored: must match pipeline/run_shop.py

DEBUG = os.environ.get("DUKAAN_DEBUG") == "1"
SECRET_KEY = os.environ.get("DUKAAN_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("Set DUKAAN_SECRET_KEY, or DUKAAN_DEBUG=1 for development on this computer.")
    SECRET_KEY = "development-only-not-a-secret"
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("DUKAAN_ALLOWED_HOSTS", "").split(",") if h.strip()]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
    "accounts",
    "shops",
    "uploads",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.auth.middleware.LoginRequiredMiddleware",  # private unless a view says otherwise
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "dukaan_web.urls"
WSGI_APPLICATION = "dukaan_web.wsgi.application"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.template.context_processors.i18n",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]

if os.environ.get("DUKAAN_WEB_DATABASE"):
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["DUKAAN_WEB_DATABASE"],
        "HOST": os.environ.get("PGHOST", "localhost"),
        "PORT": os.environ.get("PGPORT", "5432"),
        "USER": os.environ.get("PGUSER", "postgres"),
        "PASSWORD": os.environ.get("PGPASSWORD", ""),
    }}
else:
    WEB_DATA.mkdir(parents=True, exist_ok=True)
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": WEB_DATA / "web.sqlite3",
        "OPTIONS": {"timeout": 20, "transaction_mode": "IMMEDIATE"},
    }}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [{"NAME": f"django.contrib.auth.password_validation.{name}"} for name in (
    "UserAttributeSimilarityValidator", "MinimumLengthValidator", "CommonPasswordValidator", "NumericPasswordValidator")]
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "shops:list"
LOGOUT_REDIRECT_URL = "core:home"
PASSWORD_RESET_TIMEOUT = 24 * 60 * 60  # emailed links, for sign-up too

# Django has no Somali of its own, so describe it here; our words are in locale/so.
django.conf.locale.LANG_INFO["so"] = {"bidi": False, "code": "so", "name": "Somali", "name_local": "Soomaali"}
LANGUAGES = [("en", "English"), ("so", "Soomaali")]
LANGUAGE_CODE = "en"
FORMAT_MODULE_PATH = "dukaan_web.formats"
LOCALE_PATHS = [BASE_DIR / "locale"]
USE_I18N = True
USE_TZ = True
TIME_ZONE = "Africa/Mogadishu"

STATIC_URL = "static/"
STATIC_ROOT = WEB_DATA / "static"
MEDIA_ROOT = WEB_DATA / "uploads"  # private: never served by URL
FILE_UPLOAD_PERMISSIONS = 0o600
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o700
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"  # a real one comes with hosting

# Failure messages of "uploads" can quote a shop's data: keep the server's log private.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"stderr": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "loggers": {"uploads": {"handlers": ["stderr"], "level": "INFO"}},
}

SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = SECURE_SSL_REDIRECT = not DEBUG
SECURE_HSTS_SECONDS = 0 if DEBUG else 3600
