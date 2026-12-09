from django.apps import AppConfig

from core.modules import Module


class TimelineConfig(AppConfig):
    name = "timeline"
    assistant_module = Module("timeline", "Zeitachse", "timeline:overview", "zeitachse/", "timeline.urls")
