"""Ablesungen des Wasserzählers.

Der Verbrauch wird nicht gespeichert, sondern aus den Zählerständen berechnet
(``water.stats``).
"""
from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q


class WaterMeter(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="water_meters")
    number = models.CharField("Zählernummer", max_length=100)
    manufacturer = models.CharField("Hersteller", max_length=100, blank=True)
    model = models.CharField("Modell", max_length=100, blank=True)
    installed_at = models.DateTimeField("Eingebaut am", null=True, blank=True)
    removed_at = models.DateTimeField("Ausgebaut am", null=True, blank=True)
    initial_value = models.DecimalField("Anfangsstand in m³", max_digits=10, decimal_places=3, null=True, blank=True,
                                        validators=[MinValueValidator(0)])
    final_value = models.DecimalField("Endstand in m³", max_digits=10, decimal_places=3, null=True, blank=True,
                                      validators=[MinValueValidator(0)])
    source = models.CharField("Quelle", max_length=200, blank=True)
    note = models.TextField("Bemerkung", blank=True)
    photo = models.BinaryField("Foto", null=True, blank=True)

    @classmethod
    def for_time(cls, owner, at):
        """Return the meter covering ``at``; intervals include start, exclude end."""
        return cls.objects.filter(owner=owner).defer("photo").filter(
            Q(installed_at__isnull=True) | Q(installed_at__lte=at),
        ).filter(Q(removed_at__isnull=True) | Q(removed_at__gt=at)).first()

    class Meta:
        ordering = ["installed_at", "number"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "number"], name="water_meter_owner_number"),
            models.CheckConstraint(
                condition=Q(removed_at__isnull=True) | Q(installed_at__isnull=True) | Q(removed_at__gt=models.F("installed_at")),
                name="water_meter_positive_interval",
            ),
            models.CheckConstraint(
                condition=Q(initial_value__isnull=True) | Q(initial_value__gte=0),
                name="water_meter_initial_not_negative",
            ),
            models.CheckConstraint(
                condition=Q(final_value__isnull=True) | Q(final_value__gte=0), name="water_meter_final_not_negative",
            ),
        ]


class Reading(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="water_readings")
    meter = models.ForeignKey(WaterMeter, null=True, blank=True, on_delete=models.PROTECT, related_name="readings")
    measured_at = models.DateTimeField("Abgelesen am")
    value = models.DecimalField("Zählerstand in m³", max_digits=10, decimal_places=3,
                                validators=[MinValueValidator(0)])
    # Zusatzverbraucher, die am Tag der Ablesung oder am Vortag aktiv waren.
    pool = models.BooleanField("Pool", default=False)
    cistern = models.BooleanField("Zisterne", default=False)
    watering = models.BooleanField("Gießen", default=False)
    note = models.TextField("Bemerkung", blank=True)

    @property
    def extras(self):
        fields = (self._meta.get_field(name) for name in ("pool", "cistern", "watering"))
        return [field.verbose_name for field in fields if getattr(self, field.name)]

    class Meta:
        ordering = ["-measured_at"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "measured_at"], name="water_reading_owner_measured_at"),
            models.CheckConstraint(condition=Q(value__gte=0), name="water_reading_not_negative"),
        ]


class WaterPhoto(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="water_photos")
    meter = models.ForeignKey(WaterMeter, null=True, blank=True, on_delete=models.SET_NULL, related_name="captures")
    measured_at = models.DateTimeField()
    image = models.BinaryField()
    detected_value = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    reading = models.OneToOneField(Reading, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="water_photo")
    capture_id = models.UUIDField()
    pinned = models.BooleanField(default=False, db_default=False)

    class Meta:
        ordering = ["-measured_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "capture_id"], name="water_photo_owner_capture"),
        ]
