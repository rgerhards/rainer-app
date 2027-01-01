"""Von Hand gemessene Regenmengen."""
from datetime import timedelta

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone


class Measurement(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="rain_measurements")
    measured_at = models.DateTimeField("Gemessen am")
    # Die Obergrenze fängt Tippfehler ab, etwa ein vergessenes Komma.
    amount = models.DecimalField("Regenmenge in mm", max_digits=5, decimal_places=2,
                                 validators=[MinValueValidator(0), MaxValueValidator(500)])
    note = models.TextField("Bemerkung", blank=True)

    @property
    def rain_day(self):
        """Der Messwert zählt für den Tag vor der Messung (Ortszeit)."""
        return timezone.localdate(self.measured_at) - timedelta(days=1)

    @property
    def amount_text(self):
        return f"{self.amount.normalize():f}".replace(".", ",")

    class Meta:
        ordering = ["-measured_at"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "measured_at"], name="rain_owner_measured_at"),
            models.CheckConstraint(condition=Q(amount__gte=0), name="rain_amount_not_negative"),
        ]
