"""Ablesungen des Wasserzählers.

Der Verbrauch wird nicht gespeichert, sondern aus den Zählerständen berechnet
(``water.stats``).
"""
from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q


class Reading(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="water_readings")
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
