from django.conf import settings
from django.db import models
from django.db.models import F


class Track(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    source_id = models.CharField(max_length=32)
    source_sha256 = models.CharField(max_length=64)
    original_gpx = models.BinaryField()
    imported_at = models.DateTimeField(auto_now_add=True)
    title = models.CharField(max_length=250, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    point_count = models.PositiveIntegerField()
    valid_point_count = models.PositiveIntegerField()
    segments = models.JSONField()
    geometry_sha256 = models.CharField(max_length=64, blank=True)
    route_sample = models.JSONField(default=list, blank=True)
    distance_m = models.PositiveBigIntegerField()
    duration_s = models.PositiveBigIntegerField(null=True, blank=True)
    moving_time_s = models.PositiveBigIntegerField(null=True, blank=True)
    ascent_m = models.PositiveIntegerField(null=True, blank=True)
    descent_m = models.PositiveIntegerField(null=True, blank=True)
    max_speed_kmh = models.FloatField(null=True, blank=True)
    quality_issues = models.JSONField()
    analysis_version = models.PositiveSmallIntegerField()

    class Meta:
        ordering = [F("started_at").desc(nulls_last=True), "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "source_id"], name="track_owner_outdooractive_id"),
        ]
        indexes = [
            models.Index(fields=["owner", "started_at"], name="track_owner_started_idx"),
            models.Index(fields=["owner", "geometry_sha256"], name="track_owner_geometry_idx"),
        ]


class TrackEndMarker(models.Model):
    track = models.OneToOneField(Track, on_delete=models.CASCADE, related_name="end_marker")
    # A null index records an intentional reset and prevents automatic corrections.
    end_index = models.PositiveIntegerField(null=True, blank=True)
    source_sha256 = models.CharField(max_length=64)
    reason = models.CharField(max_length=250)
    automatic = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class TrackVacationAssignment(models.Model):
    track = models.OneToOneField(Track, on_delete=models.CASCADE, related_name="vacation_assignment")
    # A row without a vacation records the explicit decision that the track belongs to no vacation.
    vacation = models.ForeignKey(
        "vacations.Vacation", on_delete=models.CASCADE, related_name="track_assignments", blank=True, null=True,
    )
    automatic = models.BooleanField(default=False)
    reviewed_at = models.DateTimeField(auto_now=True)


class Hike(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    standard_track = models.OneToOneField(Track, on_delete=models.PROTECT, related_name="reference_hike")
    name = models.CharField("Name", max_length=180)
    description = models.TextField("Beschreibung", blank=True)
    variants = models.TextField("Startpunkte und Varianten", blank=True)
    memories = models.TextField("Erinnerungen und Besonderheiten", blank=True)

    def __str__(self):
        return self.name


class HikeVisit(models.Model):
    hike = models.ForeignKey(Hike, on_delete=models.CASCADE, related_name="visits")
    track = models.ForeignKey(Track, null=True, on_delete=models.CASCADE)
    timeline_day = models.DateField(null=True)
    confirmed = models.BooleanField(default=False)
    notes = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["hike", "track"], name="hike_track_once"),
            models.UniqueConstraint(fields=["hike", "timeline_day"], name="hike_day_once"),
            models.CheckConstraint(
                condition=models.Q(track__isnull=False, timeline_day__isnull=True)
                | models.Q(track__isnull=True, timeline_day__isnull=False),
                name="hike_one_source",
            ),
        ]


class HikePhoto(models.Model):
    hike = models.ForeignKey(Hike, on_delete=models.CASCADE, related_name="photos")
    image = models.BinaryField()

    class Meta:
        ordering = ["pk"]
