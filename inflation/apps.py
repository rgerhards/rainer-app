from django.apps import AppConfig

from core.modules import Module


class InflationConfig(AppConfig):
    name = "inflation"
    assistant_module = Module(
        "inflation", "Inflation", "inflation:overview", "inflation/", "inflation.urls", offline=False,
    )
