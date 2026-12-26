from django.conf import settings
from django.db import models


class Flight(models.Model):
    class Provider(models.TextChoices):
        ADSB_LOL = "adsb.lol", "adsb.lol"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    vacation = models.ForeignKey(
        "vacations.Vacation", null=True, blank=True, on_delete=models.SET_NULL, related_name="flights",
    )
    day = models.DateField()
    origin = models.CharField(max_length=3)
    destination = models.CharField(max_length=3)
    number = models.CharField(max_length=16)
    callsign = models.CharField(max_length=8)
    registration = models.CharField(max_length=16, blank=True)
    aircraft_type = models.CharField(max_length=8, blank=True)
    icao = models.CharField(max_length=6)
    provider = models.CharField(max_length=32, choices=Provider)
    source_url = models.URLField(max_length=1000)
    samples = models.JSONField()
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField()
    imported_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "icao", "started_at"], name="timeline_unique_flight"),
            models.CheckConstraint(condition=models.Q(ended_at__gt=models.F("started_at")), name="timeline_flight_time"),
        ]
        indexes = [models.Index(fields=["owner", "day"], name="timeline_flight_day")]
