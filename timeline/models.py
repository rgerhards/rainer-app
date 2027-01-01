from django.conf import settings
from django.db import models

from .ev_models import ChargingSite, DrivePlan
from .flight_models import Flight
from .mode_models import MovementDay, RoutingComparisonDay


class TimelineSource(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    sha256 = models.CharField(max_length=64)
    original = models.BinaryField()
    inspection = models.JSONField()
    imported_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "sha256"], name="timeline_unique_owner_source"),
        ]


class TimelineRecord(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    sha256 = models.CharField(max_length=64)
    kind = models.CharField(max_length=24)
    payload = models.JSONField(null=True)
    local_start = models.DateField(null=True)
    local_end = models.DateField(null=True)
    started_at = models.DateTimeField(null=True)
    ended_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "sha256"], name="timeline_unique_owner_record"),
        ]
        indexes = [
            models.Index(fields=["owner", "kind", "started_at", "ended_at"], name="timeline_record_time"),
            models.Index(fields=["owner", "local_start", "local_end"], name="timeline_record_local_day"),
        ]


class TimelineOccurrence(models.Model):
    source = models.ForeignKey(TimelineSource, on_delete=models.CASCADE)
    record = models.ForeignKey(TimelineRecord, on_delete=models.CASCADE, related_name="occurrences")
    section = models.CharField(max_length=24)
    ordinal = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["source", "section", "ordinal"], name="timeline_unique_source_position"),
        ]


class TimelinePoint(models.Model):
    record = models.ForeignKey(TimelineRecord, on_delete=models.CASCADE, related_name="points")
    ordinal = models.PositiveIntegerField()
    latitude = models.FloatField()
    longitude = models.FloatField()
    observed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["record", "ordinal"], name="timeline_unique_record_point"),
        ]
        indexes = [
            models.Index(fields=["record", "latitude", "longitude"], name="timeline_point_coordinates"),
        ]


class DiaryWaypoint(models.Model):
    """A manually inserted diary point, or an untimed shape point across a gap."""
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    day = models.DateField()
    before_point = models.UUIDField()
    after_point = models.UUIDField()
    position = models.PositiveIntegerField(default=0, db_default=0)
    recorded_at = models.DateTimeField(null=True, blank=True)
    latitude = models.FloatField()
    longitude = models.FloatField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "day", "before_point", "after_point", "position"],
                name="timeline_unique_waypoint_position",
            ),
            models.UniqueConstraint(
                fields=["owner", "day", "before_point", "after_point", "recorded_at"],
                name="timeline_unique_waypoint_time",
            ),
        ]
        indexes = [models.Index(fields=["owner", "day"], name="timeline_waypoint_day")]
