from django.urls import include, path

from core import pwa
from core.app_settings import app_settings
from core.dashboard import dashboard, dashboard_settings
from core.modules import enabled_modules

urlpatterns = [
    path("", dashboard, name="home"),
    path("startseite/anpassen/", dashboard_settings, name="dashboard_settings"),
    path("einstellungen/", app_settings, name="app_settings"),
    path("manifest.webmanifest", pwa.manifest, name="pwa_manifest"),
    path("sw.js", pwa.service_worker, name="pwa_worker"),
    path("offline/", pwa.offline, name="pwa_offline"),
    path("anmeldung/", include("accounts.urls")),
    *(path(module.url_prefix, include(module.urls)) for module in enabled_modules()),
]
