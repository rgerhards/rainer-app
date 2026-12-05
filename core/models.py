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
