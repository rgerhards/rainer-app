from django.conf import settings
from django.db import models


class MovementDay(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    day = models.DateField()
    source_fingerprint = models.CharField(max_length=64)
    segments = models.JSONField(default=list)
    match_pending = models.BooleanField(default=False)
    analyzed_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "day"], name="timeline_unique_movement_day"),
        ]
