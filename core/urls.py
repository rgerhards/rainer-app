from django.urls import include, path

from core import agent_views, pwa
from core.app_settings import app_settings, save_departure_preferences, save_modules, save_voice_debug, sharing_settings
from core.dashboard import dashboard, dashboard_settings, week_preview
from core.esri import esri_tile_usage
from core.master_data import master_data
from core.modules import enabled_modules

urlpatterns = [
    path("", dashboard, name="home"),
    path("startseite/bewegung/", week_preview, name="week_preview"),
    path("startseite/anpassen/", dashboard_settings, name="dashboard_settings"),
    path("stammdaten/", master_data, name="master_data"),
    path("einstellungen/", app_settings, name="app_settings"),
    path("einstellungen/module/", save_modules, name="save_modules"),
    path("einstellungen/abfahrtsphase/", save_departure_preferences, name="save_departure_preferences"),
    path("einstellungen/aufgaben-ki-diagnose/", save_voice_debug, name="save_voice_debug"),
    path("einstellungen/freigaben/", sharing_settings, name="sharing_settings"),
    path("einstellungen/esri-kacheln/", esri_tile_usage, name="esri_tile_usage"),
    path("manifest.webmanifest", pwa.manifest, name="pwa_manifest"),
    path("sw.js", pwa.service_worker, name="pwa_worker"),
    path("offline/", pwa.offline, name="pwa_offline"),
    path("anmeldung/", include("accounts.urls")),
    path("agent-zugaenge/", agent_views.manage, name="agent_tokens"),
    path("agent-zugaenge/<int:pk>/widerrufen/", agent_views.revoke, name="agent_token_revoke"),
    *(path(module.url_prefix, include(module.urls)) for module in enabled_modules()),
]
