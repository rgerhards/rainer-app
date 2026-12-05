from django.urls import include, path

from core.dashboard import dashboard, dashboard_settings, price_history
from core.modules import enabled_modules

urlpatterns = [
    path("", dashboard, name="home"),
    path("startseite/anpassen/", dashboard_settings, name="dashboard_settings"),
    path("energie/strompreis/", price_history, name="electricity_price_history"),
    path("anmeldung/", include("accounts.urls")),
    *(path(module.url_prefix, include(module.urls)) for module in enabled_modules()),
]
