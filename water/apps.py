from django.apps import AppConfig

from core.modules import Module


class WaterConfig(AppConfig):
    name = "water"
    assistant_module = Module(
        "water", "Wasserverbrauch", "water:overview", "wasser/", "water.urls",
        dashboard_provider="water.views.dashboard_cards",
    )
