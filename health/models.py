import json
from uuid import uuid4

from django.conf import settings
from django.db import models
from django.views.decorators.debug import sensitive_variables


class PrivateHealthEntry(models.Model):
    class Meta:
        abstract = True

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    encrypted_payload = models.BinaryField()

    @sensitive_variables()
    def set_details(self, details: dict[str, str]) -> None:
        from .google import data_cipher

        self.encrypted_payload = data_cipher().encrypt(json.dumps(details, ensure_ascii=False).encode())

    @sensitive_variables()
    def get_details(self) -> dict[str, str]:
        from .google import HealthError, data_cipher, decrypt

        try:
            details = json.loads(decrypt(data_cipher(), self.encrypted_payload))
        except json.JSONDecodeError:
            raise HealthError(GoogleHealthConnection.Error.CONFIG) from None
        if not isinstance(details, dict) or not all(isinstance(value, str) for value in details.values()):
            raise HealthError(GoogleHealthConnection.Error.CONFIG)
        return details


class Vaccination(PrivateHealthEntry):
    pass


class JournalEntry(PrivateHealthEntry):
    pass


class GoogleHealthConnection(models.Model):
    class Error(models.TextChoices):
        CONFIG = "config", "Google Health ist auf dem Server nicht vollständig eingerichtet."
        TOKEN = "token", "Der Zugriff ist abgelaufen oder wurde widerrufen. Bitte erneut verbinden."
        NOT_LINKED = "not_linked", (
            "Melde dich zuerst mit diesem Konto in der Google-Health-App an "
            "oder übertrage dein bisheriges Fitbit-Konto zu Google. Verbinde den Zugang danach erneut."
        )
        ACCESS = "access", "Google Health verweigert den Lesezugriff. Bitte API und Freigabe prüfen."
        NETWORK = "network", "Google Health ist vorübergehend nicht erreichbar. Bitte erneut versuchen."
        RATE_LIMIT = "rate_limit", "Google Health hat zu viele Anfragen erhalten. Der Abruf wird später fortgesetzt."
        RESPONSE = "response", "Google Health hat unerwartete Messdaten zurückgegeben."
        LIMIT = "limit", "Der Abruf hat sein Zeit- oder Seitenlimit erreicht. Bitte erneut versuchen."
        PAGE_TOKEN = "page_token", "Die Google-Abrufseite ist abgelaufen. Das Zeitfenster wird erneut abgefragt."
        WINDOW_SIZE = "window_size", "Zeitfenster blockiert. Google Health hat zu viele Seiten geliefert."
        PAGE_BLOCKED = "page_blocked", "Zeitfenster blockiert. Google hat die Fortsetzung wiederholt abgelehnt."

    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    encrypted_google_user_id = models.BinaryField()
    encrypted_refresh_token = models.BinaryField()
    sync_id = models.UUIDField(null=True)
    last_started_at = models.DateTimeField(null=True)
    last_succeeded_at = models.DateTimeField(null=True)
    last_count = models.PositiveIntegerField(default=0)
    last_error = models.CharField(max_length=20, choices=Error.choices, blank=True)
    archive_authorized = models.BooleanField(default=False)
    routes_authorized = models.BooleanField(default=False)
    weight_write_authorized = models.BooleanField(default=False, db_default=False)
    encrypted_archive_key = models.BinaryField(null=True)
    retry_at = models.DateTimeField(null=True)


class GoogleHealthAuthorization(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    session_hash = models.CharField(max_length=64)
    state_hash = models.CharField(max_length=64)
    encrypted_verifier = models.BinaryField()
    expires_at = models.DateTimeField()
    consumed = models.BooleanField(default=False)
    archive_consent = models.BooleanField(default=False)
    routes_consent = models.BooleanField(default=False)
    weight_write_consent = models.BooleanField(default=False, db_default=False)


class CapturedWeight(PrivateHealthEntry):
    class ExportState(models.TextChoices):
        PENDING = "pending"
        UNCERTAIN = "uncertain"
        EXPORTED = "exported"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    client_id = models.UUIDField()
    export_connection = models.ForeignKey(GoogleHealthConnection, null=True, on_delete=models.SET_NULL)
    export_state = models.CharField(max_length=9, choices=ExportState.choices, default=ExportState.PENDING)
    retry_at = models.DateTimeField(null=True)
    google_source_key = models.CharField(max_length=64, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "client_id"], name="health_captured_weight_client_id"),
        ]

    @property
    def exported(self):
        return self.export_state == self.ExportState.EXPORTED

    @property
    def source_key(self):
        return f"local:{self.pk}"


class WeightTareSettings(models.Model):
    DEFAULT_GRAMS = 100
    MAX_GRAMS = 9999

    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True)
    tare_grams = models.PositiveSmallIntegerField(default=DEFAULT_GRAMS)
    tare_version = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(tare_grams__range=(0, 9999)), name="health_weight_tare_range",
            ),
        ]


class ScalePhoto(PrivateHealthEntry):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    client_id = models.UUIDField()
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, db_index=True)
    pinned = models.BooleanField(default=False)
    encrypted_photo = models.BinaryField(null=True)
    encrypted_crop = models.BinaryField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "client_id"], name="health_scale_photo_client_id"),
        ]


class WeightMeasurement(models.Model):
    connection = models.ForeignKey(GoogleHealthConnection, on_delete=models.CASCADE)
    source_key = models.CharField(max_length=64)
    encrypted_payload = models.BinaryField()
    position = models.PositiveIntegerField()
    missing_once = models.BooleanField(default=False)

    class Meta:
        ordering = ["position", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["connection", "source_key"], name="health_weight_source_key"),
        ]
        indexes = [models.Index(fields=["connection", "position"], name="health_weight_timeline")]


class ArchiveStream(models.Model):
    connection = models.ForeignKey(GoogleHealthConnection, on_delete=models.CASCADE)
    kind = models.CharField(max_length=32)
    fresh_until = models.DateField(null=True)
    history_before = models.DateField(null=True)
    window_start = models.DateField(null=True)
    window_end = models.DateField(null=True)
    window_backfill = models.BooleanField(default=False)
    prefer_history = models.BooleanField(default=False)
    encrypted_page_token = models.BinaryField(null=True)
    page_number = models.PositiveIntegerField(default=0)
    window_restarts = models.PositiveIntegerField(default=0)
    paused_backfill = models.JSONField(default=dict, blank=True)
    encrypted_paused_backfill_token = models.BinaryField(null=True)
    last_attempted_at = models.DateTimeField(null=True)
    last_succeeded_at = models.DateTimeField(null=True)
    last_fresh_at = models.DateTimeField(null=True)
    last_error = models.CharField(max_length=20, choices=GoogleHealthConnection.Error.choices, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["connection", "kind"], name="health_archive_stream"),
        ]


class ArchiveMeasurement(models.Model):
    stream = models.ForeignKey(ArchiveStream, on_delete=models.CASCADE)
    source_key = models.CharField(max_length=64)
    day_key = models.CharField(max_length=64)
    encrypted_payload = models.BinaryField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["stream", "source_key"], name="health_archive_source"),
        ]
        indexes = [models.Index(fields=["stream", "day_key", "id"], name="health_archive_day")]


class ExerciseRoute(models.Model):
    """Keep the original export out of the hot path for charts and exercise summaries."""
    measurement = models.OneToOneField(ArchiveMeasurement, on_delete=models.CASCADE, related_name="route")
    encrypted_identifier = models.BinaryField()
    revision = models.CharField(max_length=64)
    file_revision = models.CharField(max_length=64, blank=True)
    encrypted_tcx = models.BinaryField(null=True)
    pending = models.BooleanField(default=True)
    retry_at = models.DateTimeField(null=True)
    last_error = models.CharField(max_length=20, blank=True)
