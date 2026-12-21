from django.conf import settings
from django.db import models
from django.db.models import F, Q


class VacationSource(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.CharField(max_length=180)
    text = models.TextField()
    checksum = models.CharField(max_length=64)
    imported_at = models.DateTimeField(auto_now_add=True)
    manual = models.BooleanField(default=False, db_default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "checksum"], name="vacation_source_owner_checksum"),
        ]


class Vacation(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Zu prüfen"
        CONFIRMED = "confirmed", "Bestätigt"
        DUPLICATE = "duplicate", "Dublette"
        NOTE = "note", "Nur Notiz"

    source = models.ForeignKey(VacationSource, on_delete=models.CASCADE, related_name="entries")
    first_line = models.PositiveIntegerField()
    last_line = models.PositiveIntegerField()
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    destination = models.CharField(max_length=250, blank=True)
    hotel = models.CharField(max_length=160, blank=True, db_default="")
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    period = models.CharField(max_length=120, blank=True)
    notes = models.TextField(blank=True)
    import_note = models.CharField(max_length=250, blank=True)
    status = models.CharField(max_length=9, choices=Status, default=Status.PENDING)

    class Meta:
        ordering = [
            F("year").desc(nulls_last=True), F("start_date").desc(nulls_last=True), "source_id", "first_line", "pk",
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(first_line__gte=1) & Q(last_line__gte=F("first_line")),
                name="vacation_valid_source_lines",
            ),
            models.CheckConstraint(
                condition=(
                    Q(end_date__isnull=True)
                    | (Q(start_date__isnull=False) & Q(end_date__gte=F("start_date")))
                ),
                name="vacation_valid_date_range",
            ),
        ]


class VacationPhoto(models.Model):
    MAX_PHOTOS = 3

    vacation = models.ForeignKey(Vacation, on_delete=models.CASCADE, related_name="photos")
    slot = models.PositiveSmallIntegerField()
    image = models.BinaryField()
    original_image = models.BinaryField()
    checksum = models.CharField(max_length=64)

    class Meta:
        ordering = ["slot"]
        constraints = [
            models.CheckConstraint(condition=Q(slot__range=(1, 3)), name="vacation_photo_valid_slot"),
            models.UniqueConstraint(fields=["vacation", "slot"], name="vacation_photo_unique_slot"),
            models.UniqueConstraint(fields=["vacation", "checksum"], name="vacation_photo_unique_checksum"),
        ]


class VacationStop(models.Model):
    vacation = models.ForeignKey(Vacation, on_delete=models.CASCADE, related_name="stops")
    name = models.CharField(max_length=160)
    latitude = models.DecimalField(max_digits=8, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(latitude__range=(-90, 90), longitude__range=(-180, 180)),
                name="vacation_stop_valid_coordinates",
            ),
        ]



class VacationWorldMap(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    revision = models.CharField(max_length=64, blank=True)
    trip_count = models.PositiveIntegerField(default=0)
    manual_count = models.PositiveIntegerField(default=0)
    track_count = models.PositiveIntegerField(default=0)
    image = models.BinaryField()
