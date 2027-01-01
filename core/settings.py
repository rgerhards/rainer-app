"""Settings for a single VM. Development mode must be explicitly enabled."""
import os
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

FOOT_OSM_FILE = os.environ.get("FOOT_OSM_FILE", "")
OSRM_URL = os.environ.get("OSRM_URL", "").rstrip("/")
OSRM_ME_URL = os.environ.get("OSRM_ME_URL", "").rstrip("/")
VALHALLA_URL = os.environ.get("VALHALLA_URL", "").rstrip("/")
EV_ROUTER = os.environ.get("EV_ROUTER", "valhalla" if VALHALLA_URL else "osrm")
if EV_ROUTER not in {"osrm", "valhalla"}:
    raise ImproperlyConfigured("EV_ROUTER must be osrm or valhalla.")
if EV_ROUTER == "valhalla" and not VALHALLA_URL:
    raise ImproperlyConfigured("EV_ROUTER=valhalla requires VALHALLA_URL.")
DIARY_ROUTER_USER = os.environ.get("DIARY_ROUTER_USER", "").strip()
VACATION_ROUTER = os.environ.get("VACATION_ROUTER", "osrm")
if VACATION_ROUTER not in {"osrm", "valhalla"}:
    raise ImproperlyConfigured("VACATION_ROUTER must be osrm or valhalla.")
if VACATION_ROUTER == "valhalla" and not VALHALLA_URL:
    raise ImproperlyConfigured("Valhalla requires VALHALLA_URL.")
BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.environ.get("APP_DEV") == "1"
SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
WEBAUTHN_ORIGIN = os.environ["APP_ORIGIN"].rstrip("/")
origin = urlsplit(WEBAUTHN_ORIGIN)
if not origin.hostname or origin.path or origin.query or origin.fragment or origin.username:
    raise ImproperlyConfigured("APP_ORIGIN must be an origin.")
if origin.scheme != "https" and not (DEBUG and origin.hostname in {"localhost", "127.0.0.1"}):
    raise ImproperlyConfigured("Set a trusted HTTPS APP_ORIGIN.")
WEBAUTHN_RP_ID = origin.hostname
ALLOWED_HOSTS = [origin.hostname]
CSRF_TRUSTED_ORIGINS = [WEBAUTHN_ORIGIN]
AUTH_FERNET_KEYS = os.environ.get("AUTH_FERNET_KEYS", "").split()
ENTSOE_API_TOKEN = os.environ.get("ENTSOE_API_TOKEN", "").strip()
# Where journeys start and end. Vacation maps hide the trip there and back.
VACATION_HOME = {"name": "Großrinderfeld", "point": (49.6667, 9.7333), "radius_m": 25_000}
# Übertragung zur Wetterseite: bleibt aus, bis der Server eingerichtet ist (rain/README.md).
RAIN_SYNC_ENABLED = os.environ.get("RAIN_SYNC_ENABLED") == "1"
RAIN_SYNC_USER = os.environ.get("RAIN_SYNC_USER", "").strip()
RAIN_SYNC_URL = os.environ.get("RAIN_SYNC_URL", "").strip()
RAIN_SYNC_TOKEN = os.environ.get("RAIN_SYNC_TOKEN", "").strip()
RAIN_SYNC_CERT = os.environ.get("RAIN_SYNC_CERT", "").strip()
RAIN_SYNC_KEY = os.environ.get("RAIN_SYNC_KEY", "").strip()
APP_MODULES = os.environ.get("APP_MODULES", "purchases lunch vacations tracks timeline investments tasks water rain").split()
if "tracks" in APP_MODULES and "vacations" not in APP_MODULES:
    raise ImproperlyConfigured("APP_MODULES must include vacations when tracks is enabled.")
INSTALLED_APPS = [
    "core", "django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions",
    "django.contrib.messages", "django.contrib.staticfiles", "accounts", "inflation",
    *APP_MODULES,
]
# Receipts and flights can reference vacations even when vacation pages are disabled.
if {"purchases", "timeline"}.intersection(APP_MODULES) and "vacations" not in APP_MODULES:
    INSTALLED_APPS.append("vacations.apps.VacationModelsConfig")
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware", "core.middleware.BrowserPolicy",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware", "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware", "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware", "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "accounts.middleware.AccountAccessMiddleware",
]
ROOT_URLCONF = "core.urls"
WSGI_APPLICATION = "core.wsgi.application"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [BASE_DIR / "templates"],
              "APP_DIRS": True, "OPTIONS": {"context_processors": [
                  "django.template.context_processors.request", "django.contrib.auth.context_processors.auth",
                  "django.contrib.messages.context_processors.messages", "core.modules.navigation",
                  "core.branding.branding"]}}]
DATABASES = {"default": {"ENGINE": "django.db.backends.postgresql", "NAME": os.getenv("PGDATABASE", "rainer_app")}}
if DEBUG and os.environ.get("APP_SQLITE"):
    DATABASES["default"] = {"ENGINE": "django.db.backends.sqlite3", "NAME": os.environ["APP_SQLITE"]}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.Argon2PasswordHasher"]
AUTH_PASSWORD_VALIDATORS = [{"NAME": "django.contrib.auth.password_validation." + name} for name in
    ["MinimumLengthValidator", "CommonPasswordValidator", "UserAttributeSimilarityValidator", "NumericPasswordValidator"]]
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "home"
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = SECURE_SSL_REDIRECT = not DEBUG
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 8 * 3600
SECURE_HSTS_SECONDS = 31536000 if not DEBUG else 0
# Enable only behind an exclusive proxy that overwrites this header.
if os.getenv("APP_TRUST_PROXY") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
LANGUAGE_CODE = "de-de"
TIME_ZONE = "Europe/Berlin"
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
STATIC_URL = "/static/"
STATIC_ROOT = Path(os.environ.get("STATIC_ROOT", BASE_DIR / "staticfiles"))
STATICFILES_DIRS = [BASE_DIR / "static"]



