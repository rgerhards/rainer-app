from django.conf import settings
from django.db import models


class DiaryScanCursor(models.Model):
    """Single resumable scan of raw diary IDs, without location data."""
    last_pk = models.PositiveBigIntegerField(default=0)


class MovementDay(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    day = models.DateField()
    source_fingerprint = models.CharField(max_length=64)
    algorithm_version = models.PositiveIntegerField(default=0, db_default=0)
    segments = models.JSONField(default=list)
    match_pending = models.BooleanField(default=False)
    analyzed_at = models.DateTimeField(auto_now=True)
    walk_version = models.CharField(max_length=64, default="", db_default="")
    walk_fingerprint = models.CharField(max_length=64, default="", db_default="")
    walk_geometry = models.JSONField(default=dict, db_default={})
    walk_pending = models.BooleanField(default=False, db_default=False)
    walk_analyzed_at = models.DateTimeField(null=True)
    history_checked_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "day"], name="timeline_unique_movement_day"),
        ]


class RoutingComparisonDay(models.Model):
    """Private, replaceable routing output for a single diary day."""
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    day = models.DateField()
    flights_enabled = models.BooleanField(default=True)
    fingerprint = models.CharField(max_length=64)
    result = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "day", "flights_enabled"], name="timeline_unique_routing_comparison_day",
            ),
        ]
