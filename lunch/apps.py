from django.apps import AppConfig

from core.modules import Module


class LunchConfig(AppConfig):
    name = "lunch"
    assistant_module = Module("lunch", "Mittagessen", "lunch:overview", "mittagessen/", "lunch.urls")
