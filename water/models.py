"""Ablesungen des Wasserzählers und Tagesmitteltemperaturen.

Der Verbrauch wird nicht gespeichert, sondern aus den Zählerständen berechnet
(``water.stats``). Temperaturen sind Wetterdaten ohne Bezug zu einem Konto.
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
    pool = models.BooleanField("Pool", default=False)
    cistern = models.BooleanField("Zisterne", default=False)
    watering = models.BooleanField("Gießen", default=False)
    note = models.TextField("Bemerkung", blank=True)

    class Meta:
        ordering = ["-measured_at"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "measured_at"], name="water_reading_owner_measured_at"),
            models.CheckConstraint(condition=Q(value__gte=0), name="water_reading_not_negative"),
        ]


class DailyTemperature(models.Model):
    date = models.DateField("Tag", unique=True)
    mean = models.DecimalField("Tagesmittel in °C", max_digits=5, decimal_places=2)

    class Meta:
        ordering = ["date"]
