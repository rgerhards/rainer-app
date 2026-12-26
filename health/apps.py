from django.apps import AppConfig

from core.modules import Module


class HealthConfig(AppConfig):
    name = "health"
    assistant_module = Module(
        "health", "Gesundheit", "health:overview", "gesundheit/", "health.urls",
        offline=False,  # Gesundheitsdaten bleiben nicht im Offline-Vorrat des Telefons.
    )
