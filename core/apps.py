from django.apps import AppConfig

from .modules import Module


class CoreConfig(AppConfig):
    name = "core"
    assistant_module = Module(
        "energy", "Energie", "energy:overview", "energie/", "core.energy_urls",
        dashboard_provider="core.energy_views.dashboard_sections",
    )
