from django.apps import AppConfig
from django.db.models.signals import pre_delete

from core.modules import Module


class TimelineConfig(AppConfig):
    name = "timeline"
    assistant_module = Module("timeline", "Zeitachse", "timeline:overview", "zeitachse/", "timeline.urls")

    def ready(self):
        if self.apps.is_installed("health"):
            pre_delete.connect(_clear_maps, sender=self.apps.get_model("health", "GoogleHealthConnection"))


def _clear_maps(sender, instance, using, **kwargs):
    from .models import DayMapCache

    DayMapCache.objects.using(using).filter(owner_id=instance.owner_id).delete()
