"""Django settings. Everything that differs between machines comes from the environment."""
import logging
from pathlib import Path
from urllib.parse import urlsplit

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

from config.env import env_bool, env_list, env_str

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent

# DATABASE_URL is only set on the hosted deployment, so it also tells us whether
# the relaxed local defaults below are allowed.
DATABASE_URL = env_str("DATABASE_URL")

# --- Core ---------------------------------------------------------------------

SECRET_KEY = env_str("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if DATABASE_URL:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set when DATABASE_URL is set.")
    # Public value, so it protects nothing. It only lets local runs start without setup.
    SECRET_KEY = "local-development-only-key-do-not-use-when-hosted"
    logger.warning("DJANGO_SECRET_KEY is not set. Using the local-only development key.")

DEBUG = env_bool("DJANGO_DEBUG", default=False)

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", default="127.0.0.1,localhost")
CORS_ALLOWED_ORIGINS = env_list(
    "CORS_ALLOWED_ORIGINS",
    default="" if DATABASE_URL else "http://127.0.0.1:5173,http://localhost:5173",
)
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")

# The hosting proxy ends HTTPS and forwards plain HTTP with this header.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

if DATABASE_URL:
    # Browsers remember for 30 days to use HTTPS only. Sent on HTTPS responses only.
    SECURE_HSTS_SECONDS = 30 * 24 * 60 * 60
    CSRF_COOKIE_SECURE = True
    # Advice from `check --deploy` that does not apply here:
    SILENCED_SYSTEM_CHECKS = [
        "security.W008",  # HTTPS redirect: the hosting proxy does it
        "security.W005",  # HSTS for subdomains: this host has none
        "security.W021",  # HSTS preload: only for whole domains, not a shared one
    ]

# Django admin and sessions are left out on purpose: the UI only uses the token API,
# and admin edits would bypass the stock rules in the service layer.
INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",
    "corsheaders",
    "core",
    "accounts",
    "warehouse",
]

MIDDLEWARE = [
    # First, so that every response (including errors) carries the CORS headers.
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
TEST_RUNNER = "config.test_runner.FastPasswordTestRunner"

# --- Database -----------------------------------------------------------------

if DATABASE_URL:
    url = urlsplit(DATABASE_URL)
    if url.scheme not in ("postgres", "postgresql"):
        raise ImproperlyConfigured("DATABASE_URL must be a postgres:// or postgresql:// URL.")
    database = dj_database_url.parse(DATABASE_URL, conn_max_age=60, conn_health_checks=True)
    if url.hostname not in ("localhost", "127.0.0.1", "::1"):
        # setdefault keeps a stricter sslmode if the URL already asks for one.
        database.setdefault("OPTIONS", {}).setdefault("sslmode", "require")
else:
    database = {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": env_str("SQLITE_PATH", str(BASE_DIR / "db.sqlite3")),
        "OPTIONS": {
            # Wait for another writer instead of failing with "database is locked".
            "timeout": 20,
            # Take the write lock when a transaction starts. SQLite has no row locks,
            # so this is what makes one stock change wait for another.
            "transaction_mode": "IMMEDIATE",
        },
    }

DATABASES = {"default": database}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Users and passwords ------------------------------------------------------

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# --- REST framework -----------------------------------------------------------

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.TokenAuthentication"],
    # Endpoints are private unless they opt out.
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "EXCEPTION_HANDLER": "config.exceptions.api_exception_handler",
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}

# --- Language, time, static files ---------------------------------------------

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# --- Logging ------------------------------------------------------------------

# Django only prints errors to the console when DEBUG is on. Print them always, so
# tracebacks reach the hosting logs.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simple": {"format": "{levelname} {name}: {message}", "style": "{"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "simple"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
}
