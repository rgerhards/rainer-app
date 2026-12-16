from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models


class DashboardPreferences(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    pinned_modules = models.JSONField(default=list)
    visible_options = models.JSONField(default=list)


class EnergySnapshot(models.Model):
    source = models.CharField(max_length=32, primary_key=True)
    data = models.JSONField(encoder=DjangoJSONEncoder)
    updated_at = models.DateTimeField(auto_now=True)


class AppConfiguration(models.Model):
    """Gemeinsame Einstellungen der App. Es gibt genau eine Zeile (pk=1)."""

    # Bewusst unverschlüsselt: Der Schlüssel landet ohnehin in den Kachel-URLs im Browser.
    esri_api_key = models.CharField(max_length=1024, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def current(cls):
        return cls.objects.filter(pk=1).first() or cls(pk=1)
