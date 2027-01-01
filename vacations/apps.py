from django.apps import AppConfig

from core.modules import Module


class VacationsConfig(AppConfig):
    name = "vacations"
    assistant_module = Module(
        "vacations", "Urlaubshistorie", "vacations:overview", "urlaubshistorie/", "vacations.urls",
        offline=False,
        agent_scopes=(
            ("vacations.booking_import", "Buchungen in eigene private Reiseentwürfe importieren"),
            ("vacations.atlas_read", "Eigene Reiseatlas-Einträge lesen"),
            ("vacations.atlas_write", "Eigene Reiseatlas-Einträge anlegen und bearbeiten"),
        ),
    )


class VacationModelsConfig(AppConfig):
    """Provide the receipt foreign key without publishing vacation routes."""

    default = False
    name = "vacations"
