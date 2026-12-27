"""Settings for the shop web app. Safe by default: development mode must be asked for.

    DUKAAN_DEBUG=1              development on this computer
    DUKAAN_WEB_DATABASE         PostgreSQL database for accounts and uploads, on the server the PG* variables name;
                                without it, a SQLite file in data/web/
    DUKAAN_WEB_DATABASE_USER, DUKAAN_WEB_DATABASE_PASSWORD
                                its own user (default: PGUSER and PGPASSWORD, which the imports use)

Outside development, for the website and for the import worker:

    DUKAAN_SECRET_KEY           required, 50 characters or more, random, and never shared
    DUKAAN_ALLOWED_HOSTS        required, comma-separated host names
    DUKAAN_EMAIL_HOST           required, the SMTP server that sends sign-up and password links
    DUKAAN_EMAIL_FROM           required, the address those emails come from
    DUKAAN_EMAIL_USER, DUKAAN_EMAIL_PASSWORD
    DUKAAN_EMAIL_SECURITY       starttls (default), ssl or none
    DUKAAN_EMAIL_PORT           default: 587, 465 with ssl, 25 with none
    DUKAAN_ALERT_EMAIL          who gets a message when something stops working (manage.py watch_service)
    DUKAAN_HEARTBEAT_URL        https address of an outside service, called while all is well, that raises the
                                alarm when the calls stop
    DUKAAN_TRUST_X_REAL_IP=1    only if the proxy in front always overwrites X-Real-IP with the visitor's address
                                and is the only way in
    DUKAAN_TRUST_X_FORWARDED_PROTO=1
                                only if the proxy in front always overwrites X-Forwarded-Proto. Otherwise a
                                visitor could claim to use HTTPS

Shop sales are never stored in this database. Each shop has its own, made by pipeline/run_shop.py.
"""

import os
from pathlib import Path

import django.conf.locale
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parents[1]
REPO = BASE_DIR.parent
WEB_DATA = REPO / "data" / "web"  # git-ignored: accounts database and uploaded files
STATUS_DIR = WEB_DATA / "status"  # when the worker and the backup last did well; what the owner was told
SHOPS_DIR = REPO / "data" / "shops"  # git-ignored: must match pipeline/run_shop.py

DEBUG = os.environ.get("DUKAAN_DEBUG") == "1"
DEVELOPMENT_KEY = "development-only-not-a-secret"
SECRET_KEY = os.environ.get("DUKAAN_SECRET_KEY", "")
if DEBUG:
    SECRET_KEY = SECRET_KEY or DEVELOPMENT_KEY
elif not SECRET_KEY:
    raise ImproperlyConfigured("Set DUKAAN_SECRET_KEY, or DUKAAN_DEBUG=1 for development on this computer.")
elif len(SECRET_KEY) < 50 or DEVELOPMENT_KEY in SECRET_KEY:  # whoever guesses it can sign links and sessions
    raise ImproperlyConfigured("DUKAAN_SECRET_KEY must be random and have 50 characters or more.")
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
    "core.middleware.private_pages",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "core.middleware.limit_body",  # before the CSRF check, which reads the whole body
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.auth.middleware.LoginRequiredMiddleware",  # private unless a view says otherwise
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

if os.environ.get("DUKAAN_TRUST_X_REAL_IP") == "1":
    MIDDLEWARE.insert(0, "core.middleware.visitor_address")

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
        "USER": os.environ.get("DUKAAN_WEB_DATABASE_USER") or os.environ.get("PGUSER", "postgres"),
        "PASSWORD": os.environ.get("DUKAAN_WEB_DATABASE_PASSWORD") or os.environ.get("PGPASSWORD", ""),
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
MAX_FORM_BYTES = 100_000  # every page except the upload page
MAX_SHOPS_PER_PERSON = 5  # each shop is a database of its own

if DEBUG:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
else:  # never the console: its output, with every sign-up and password link, ends up in the server's log
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_HOST = os.environ.get("DUKAAN_EMAIL_HOST", "")
    DEFAULT_FROM_EMAIL = SERVER_EMAIL = os.environ.get("DUKAAN_EMAIL_FROM", "")
    if not EMAIL_HOST or not DEFAULT_FROM_EMAIL:
        raise ImproperlyConfigured("Set DUKAAN_EMAIL_HOST and DUKAAN_EMAIL_FROM: people sign up by email.")
    EMAIL_HOST_USER = os.environ.get("DUKAAN_EMAIL_USER", "")
    EMAIL_HOST_PASSWORD = os.environ.get("DUKAAN_EMAIL_PASSWORD", "")
    security = os.environ.get("DUKAAN_EMAIL_SECURITY", "starttls")
    if security not in ("starttls", "ssl", "none"):
        raise ImproperlyConfigured("DUKAAN_EMAIL_SECURITY must be starttls, ssl or none.")
    EMAIL_USE_TLS, EMAIL_USE_SSL = security == "starttls", security == "ssl"
    EMAIL_PORT = int(os.environ.get("DUKAAN_EMAIL_PORT") or {"starttls": 587, "ssl": 465, "none": 25}[security])
    EMAIL_TIMEOUT = 15  # seconds; the visitor is waiting

ALERT_EMAIL = os.environ.get("DUKAAN_ALERT_EMAIL", "")
HEARTBEAT_URL = os.environ.get("DUKAAN_HEARTBEAT_URL", "")
if HEARTBEAT_URL and not HEARTBEAT_URL.startswith("https://"):
    raise ImproperlyConfigured("DUKAAN_HEARTBEAT_URL must start with https://.")
WATCH_SECONDS = int(os.environ.get("DUKAAN_WATCH_SECONDS") or 300)
WORKER_SILENT_SECONDS = int(os.environ.get("DUKAAN_WORKER_SILENT_SECONDS") or 180)  # longer than an update takes

# Failure messages of "uploads" can quote a shop's data: keep the server's log private.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"stderr": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "loggers": {name: {"handlers": ["stderr"], "level": "INFO"} for name in ("uploads", "watch")},
}

SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = SECURE_SSL_REDIRECT = not DEBUG
SECURE_REDIRECT_EXEMPT = [r"^healthz/$"]  # asked from inside the server, without HTTPS
SECURE_HSTS_SECONDS = 0 if DEBUG else 3600
if os.environ.get("DUKAAN_TRUST_X_FORWARDED_PROTO") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
