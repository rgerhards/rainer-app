from django.urls import include, path

from core.app_settings import app_settings
from core.dashboard import dashboard, dashboard_settings
from core.modules import enabled_modules

urlpatterns = [
    path("", dashboard, name="home"),
    path("startseite/anpassen/", dashboard_settings, name="dashboard_settings"),
    path("einstellungen/", app_settings, name="app_settings"),
    path("anmeldung/", include("accounts.urls")),
    *(path(module.url_prefix, include(module.urls)) for module in enabled_modules()),
]
