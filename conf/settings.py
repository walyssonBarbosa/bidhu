"""Django settings for the BIDHU project.

Secrets and deployment options come from environment variables so that
nothing sensitive lives in the repository.
"""
import os
from pathlib import Path

from django.core.management.utils import get_random_secret_key

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = os.environ.get("BIDHU_DEBUG", "1") == "1"

SECRET_KEY = os.environ.get("BIDHU_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise RuntimeError("Set BIDHU_SECRET_KEY when BIDHU_DEBUG=0.")
    # Development only: a throwaway key per process.
    SECRET_KEY = get_random_secret_key()

ALLOWED_HOSTS = [h for h in os.environ.get("BIDHU_ALLOWED_HOSTS", "").split(",") if h]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "conf.urls"
WSGI_APPLICATION = "wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# Contact form. Without BIDHU_EMAIL_HOST_USER, messages go to the console.
EMAIL_HOST = os.environ.get("BIDHU_EMAIL_HOST", "smtp.gmail.com")
EMAIL_PORT = int(os.environ.get("BIDHU_EMAIL_PORT", "587"))
EMAIL_USE_TLS = True
EMAIL_HOST_USER = os.environ.get("BIDHU_EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("BIDHU_EMAIL_HOST_PASSWORD", "")
CONTACT_EMAIL = os.environ.get("BIDHU_CONTACT_EMAIL", EMAIL_HOST_USER)
if not EMAIL_HOST_USER:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# SDSS SkyServer endpoints (override to point at another data release).
SDSS_SQL_URL = os.environ.get(
    "BIDHU_SDSS_SQL_URL",
    "https://skyserver.sdss.org/dr18/SkyServerWS/SearchTools/SqlSearch",
)
SDSS_IMG_URL = os.environ.get(
    "BIDHU_SDSS_IMG_URL",
    "https://skyserver.sdss.org/dr18/SkyServerWS/ImgCutout/getjpeg",
)
SDSS_TIMEOUT = 120  # seconds

# Pair detection threshold, in arcseconds (1 arcminute, as in the monograph).
PAIR_MAX_SEPARATION_ARCSEC = float(os.environ.get("BIDHU_MAX_SEP_ARCSEC", "60"))

# Largest catalogue accepted by the import form, in bytes.
MAX_CATALOG_BYTES = 100 * 1024 * 1024
