"""Von Hand gemessene Regenmengen und Schneebeobachtungen."""
import time
import uuid
from datetime import date, timedelta

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Coalesce
from django.utils import timezone

# In wetter.regen_manuell stand bis dahin in schnee_cm der Neuschnee und in
# liegt_schnee die Schneehöhe, seitdem die Schneehöhe und ein Kennzeichen.
# Die Wetterseite liest jede Messung nach dieser Grenze, auch die aus der App.
SNOW_SWITCH = date(2023, 7, 1)


def _text(value):
    return f"{value.normalize():f}".replace(".", ",")


class MeasurementQuerySet(models.QuerySet):
    def visible(self, owner):
        return self.filter(owner=owner, deleted=False)

    def unsent(self, owner):
        """Änderungen, die der Server noch nicht bestätigt hat, auch abgelehnte."""
        return self.filter(owner=owner, version__gt=Coalesce(F("synced_version"), 0)).exclude(
            # Unverändert aus regen_manuell übernommen: Diesen Stand hat die Wetterseite bereits.
            legacy_at__isnull=False, version=1,
        )


class Measurement(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="rain_measurements")
    measured_at = models.DateTimeField("Gemessen am")
    # Die Obergrenze fängt Tippfehler ab, etwa ein vergessenes Komma.
    amount = models.DecimalField("Regenmenge in mm", max_digits=5, decimal_places=2,
                                 validators=[MinValueValidator(0), MaxValueValidator(500)])
    snow_depth = models.DecimalField("Schneehöhe in cm", max_digits=4, decimal_places=1, null=True, blank=True,
                                     validators=[MinValueValidator(0), MaxValueValidator(300)])
    snow_cover = models.BooleanField("Schnee liegt", default=False, db_default=False)
    # Nur in Altdaten vor SNOW_SWITCH erfasst.
    new_snow = models.DecimalField("Neuschnee in cm", max_digits=4, decimal_places=1, null=True, blank=True,
                                   validators=[MinValueValidator(0), MaxValueValidator(300)])
    note = models.TextField("Bemerkung", blank=True)

    # Abgleich mit der Annahmestelle der Wetterseite (rain/sync.py).
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    version = models.PositiveBigIntegerField(default=1, db_default=1, editable=False)
    # Leer: nie gesendet. 0: Senden begonnen, aber nicht bestätigt.
    synced_version = models.PositiveBigIntegerField(null=True, editable=False)
    rejected_version = models.PositiveBigIntegerField(null=True, editable=False)
    sync_error = models.CharField(max_length=200, blank=True, default="", db_default="", editable=False)
    deleted = models.BooleanField(default=False, db_default=False, editable=False)
    # zeit_messung aus regen_manuell als ISO-Text: Ortszeit ohne Zone, auch bei Zeitumstellung exakt.
    legacy_at = models.CharField(max_length=26, null=True, editable=False)

    objects = MeasurementQuerySet.as_manager()

    @property
    def rain_day(self):
        """Der Messwert zählt für den Tag vor der Messung (Ortszeit)."""
        return timezone.localdate(self.measured_at) - timedelta(days=1)

    @property
    def amount_text(self):
        return _text(self.amount)

    @property
    def snow_text(self):
        parts = []
        if self.snow_depth:
            parts.append(f"{_text(self.snow_depth)} cm")
        elif self.snow_cover:
            parts.append("liegt")
        if self.new_snow:
            parts.append(f"{_text(self.new_snow)} cm neu")
        return ", ".join(parts)

    def next_version(self):
        # Zeitbasiert (Millisekunden), damit Änderungen auch nach einer Rücksicherung der
        # Datenbank über jeder Version liegen, die der Server schon kennt.
        self.version = max(self.version + 1, (self.synced_version or 0) + 1, int(time.time() * 1000))

    def remove(self):
        """Löscht sofort, wenn der Server sie nicht kennen kann. Sonst bleibt eine Löschmarke."""
        if self.synced_version is None and self.legacy_at is None:
            self.delete()
            return
        self.deleted = True
        self.note = ""
        self.next_version()
        self.save()

    class Meta:
        ordering = ["-measured_at"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "measured_at"], condition=Q(deleted=False),
                                    name="rain_owner_measured_at_active"),
            models.UniqueConstraint(fields=["owner", "legacy_at"], name="rain_owner_legacy_at"),
            models.CheckConstraint(condition=Q(amount__gte=0), name="rain_amount_not_negative"),
        ]


class SyncState(models.Model):
    """Letztes Ergebnis der Übertragung je Konto."""
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="rain_sync_state")
    # Zugang abgewiesen: erst nach `sync_rain --retry` wieder senden.
    blocked = models.BooleanField(default=False)
    error = models.CharField(max_length=200, blank=True)
    succeeded_at = models.DateTimeField(null=True)
