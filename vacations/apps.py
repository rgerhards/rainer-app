from django.apps import AppConfig

from core.modules import Module


class VacationsConfig(AppConfig):
    name = "vacations"
    assistant_module = Module(
        "vacations", "Urlaubshistorie", "vacations:overview", "urlaubshistorie/", "vacations.urls",
        offline=False,
    )


class VacationModelsConfig(AppConfig):
    """Provide the receipt foreign key without publishing vacation routes."""

    default = False
    name = "vacations"
