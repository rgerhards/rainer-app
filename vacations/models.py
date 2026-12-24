from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.core.validators import RegexValidator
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


class VacationComment(models.Model):
    vacation = models.ForeignKey(Vacation, on_delete=models.CASCADE, related_name="comments")
    day = models.DateField(null=True, blank=True)
    text = models.TextField(max_length=5000)


class VacationPhoto(models.Model):
    MAX_PHOTOS = 3

    vacation = models.ForeignKey(Vacation, on_delete=models.CASCADE, related_name="photos")
    slot = models.PositiveSmallIntegerField()
    image = models.BinaryField()
    original_image = models.BinaryField()
    checksum = models.CharField(max_length=64)
    is_cover = models.BooleanField(default=False, db_default=False)

    class Meta:
        ordering = ["slot"]
        constraints = [
            models.CheckConstraint(condition=Q(slot__range=(1, 3)), name="vacation_photo_valid_slot"),
            models.UniqueConstraint(fields=["vacation", "slot"], name="vacation_photo_unique_slot"),
            models.UniqueConstraint(fields=["vacation", "checksum"], name="vacation_photo_unique_checksum"),
            models.UniqueConstraint(fields=["vacation"], condition=Q(is_cover=True), name="vacation_photo_unique_cover"),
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


class Accommodation(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField(max_length=180)
    location = models.CharField(max_length=200, blank=True)
    website = models.URLField(blank=True, db_default="", max_length=500)
    email = models.EmailField(blank=True, db_default="")
    phone = models.CharField(blank=True, db_default="", max_length=40)
    whatsapp = models.CharField(blank=True, db_default="", max_length=16)
    contact = models.CharField(blank=True, db_default="", max_length=160)
    notes = models.TextField(blank=True, db_default="", max_length=5000)
    thumbnail = models.BinaryField(null=True, editable=False)

    @property
    def has_photo(self):
        return bool(self.thumbnail)

    @property
    def dial_number(self):
        return "".join(c for c in self.phone if c in "+0123456789")

    latitude = models.DecimalField(max_digits=8, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    class Meta:
        ordering = ["name", "location", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "name", "location"], name="accommodation_unique_owner_place"),
            models.CheckConstraint(
                condition=(
                    Q(latitude__isnull=True, longitude__isnull=True)
                    | Q(latitude__isnull=False, longitude__isnull=False,
                        latitude__range=(-90, 90), longitude__range=(-180, 180))
                ),
                name="accommodation_valid_coordinates",
            ),
        ]

    def __str__(self):
        if self.location:
            return f"{self.name}, {self.location}"
        return self.name


class Stay(models.Model):
    apartment = models.CharField(max_length=160, blank=True)
    vacation = models.ForeignKey(Vacation, on_delete=models.CASCADE, related_name="stays")
    accommodation = models.ForeignKey(Accommodation, on_delete=models.CASCADE, related_name="stays")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["vacation", "accommodation", "apartment"], name="stay_unique_unit"),
        ]

    def __str__(self):
        return f"{self.accommodation} · {self.apartment}" if self.apartment else str(self.accommodation)

    def clean(self):
        try:
            owner_id = self.vacation.source.owner_id
            accommodation_owner_id = self.accommodation.owner_id
        except ObjectDoesNotExist:
            return
        if owner_id != accommodation_owner_id:
            raise ValidationError({"accommodation": "Urlaub und Unterkunft müssen derselben Person gehören."})


class LodgingInvoice(models.Model):
    stay = models.ForeignKey(Stay, on_delete=models.CASCADE, related_name="invoices")
    scan = models.BinaryField(editable=False)
    filename = models.CharField(max_length=255)
    checksum = models.CharField(
        max_length=64, validators=[RegexValidator(r"\A[0-9a-f]{64}\Z", "Ungültige SHA-256-Prüfsumme.")],
    )
    text = models.TextField(blank=True)
    arrival = models.DateField()
    departure = models.DateField()
    total = models.DecimalField(max_digits=12, decimal_places=2)
    lodging_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    currency = models.CharField(
        max_length=3, default="EUR", validators=[RegexValidator(r"\A[A-Z]{3}\Z", "Drei Großbuchstaben eingeben.")],
    )
    reference = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["-arrival", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["stay", "checksum"], name="invoice_unique_stay_checksum"),
            models.CheckConstraint(condition=Q(departure__gt=F("arrival")), name="invoice_valid_date_range"),
            models.CheckConstraint(condition=Q(total__gte=0), name="invoice_nonnegative_total"),
            models.CheckConstraint(
                condition=Q(lodging_amount__isnull=True) | Q(lodging_amount__gte=0, lodging_amount__lte=F("total")),
                name="invoice_valid_lodging_amount",
            ),
        ]


class InvoiceItem(models.Model):
    class Category(models.TextChoices):
        TAX = "tax", "Kurtaxe"
        BREAKFAST = "breakfast", "Frühstück"
        CLEANING = "cleaning", "Endreinigung"
        PARKING = "parking", "Parkplatz"
        OTHER = "other", "Sonstiges"

    class Unit(models.TextChoices):
        PERSON_NIGHT = "person_night", "Person und Nacht"
        NIGHT = "night", "Nacht"
        PERSON = "person", "Person"
        STAY = "stay", "Aufenthalt"
        PIECE = "piece", "Stück"

    invoice = models.ForeignKey(LodgingInvoice, on_delete=models.CASCADE, related_name="items")
    description = models.CharField(max_length=250)
    category = models.CharField(max_length=12, choices=Category)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    unit = models.CharField(max_length=12, choices=Unit)

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="invoice_item_positive_quantity"),
        ]
