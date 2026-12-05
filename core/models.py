from django.conf import settings
from django.db import models


class DashboardPreferences(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    pinned_modules = models.JSONField(default=list)
    visible_options = models.JSONField(default=list)
