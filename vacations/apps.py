from django.apps import AppConfig

from core.modules import Module


class VacationsConfig(AppConfig):
    name = "vacations"
    assistant_module = Module(
        "vacations", "Urlaubshistorie", "vacations:overview", "urlaubshistorie/", "vacations.urls",
    )
