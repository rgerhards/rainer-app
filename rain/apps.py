from django.apps import AppConfig

from core.modules import Module


class RainConfig(AppConfig):
    name = "rain"
    assistant_module = Module(
        "rain", "Regen", "rain:overview", "regen/", "rain.urls",
        dashboard_provider="rain.views.dashboard_cards",
    )
