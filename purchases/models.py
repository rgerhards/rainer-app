from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Sum


class Restaurant(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField(max_length=160)
    address = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["name", "address", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "name", "address"], name="restaurant_owner_name_address"),
        ]

    def __str__(self):
        return f"{self.name} · {self.address}" if self.address else self.name


class RestaurantVisit(models.Model):
    """Confirmed visits without a receipt. No impact on spending totals."""

    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name="visits")
    vacation = models.ForeignKey(
        "vacations.Vacation", null=True, blank=True, on_delete=models.SET_NULL, related_name="restaurant_visits",
    )
    day = models.DateField()
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    note = models.TextField(blank=True)
    rating = models.PositiveSmallIntegerField(null=True, blank=True)
    rating_comment = models.TextField(null=True, blank=True)

    class Meta:
        ordering = ["-day", "-start_time", "-pk"]
        constraints = [
            models.CheckConstraint(condition=models.Q(rating__range=(1, 5)), name="visit_rating_stars"),
            models.CheckConstraint(
                condition=models.Q(end_time__gt=models.F("start_time")), name="visit_end_after_start",
            ),
        ]


class Receipt(models.Model):
    class Status(models.TextChoices):
        CONFIRMED = "confirmed", "Bestätigt"
        REVIEW = "review", "Zu prüfen"

    class ParseSource(models.TextChoices):
        PDF = "pdf", "Original-PDF"
        ASSISTED = "assisted", "Bereitgestellter Bontext"
        SCAN = "scan", "Gescannter Kassenbon"

    class Merchant(models.TextChoices):
        NETTO = "netto", "Netto Marken-Discount"
        EDEKA = "edeka", "EDEKA"
        REWE = "rewe", "REWE"
        ALDI_SUED = "aldi_sued", "ALDI SÜD"
        MPREIS = "mpreis", "MPREIS"
        COLOSSEO = "colosseo", "Ristorante Colosseo"
        SPORT_WOELL = "sport_woell", "Sport Wöll"
        FISCHERWIRT = "fischerwirt", "Landgasthof Hotel Fischerwirt"
        DORFWIRT = "dorfwirt", "Gasthof Dorfwirt"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    comment = models.TextField(blank=True, db_default="")
    is_warranty = models.BooleanField(default=False, db_default=False)
    restaurant = models.ForeignKey(
        Restaurant, null=True, blank=True, on_delete=models.SET_NULL, related_name="receipts",
    )
    rating = models.PositiveSmallIntegerField(null=True, blank=True)
    rating_comment = models.TextField(null=True, blank=True)
    vacation = models.ForeignKey(
        "vacations.Vacation", null=True, blank=True, on_delete=models.SET_NULL, related_name="receipts",
    )
    purchase_date = models.DateField(null=True, blank=True)
    receipt_time = models.TimeField(null=True, blank=True)
    total = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=9, choices=Status, default=Status.REVIEW)
    review_reason = models.TextField(blank=True)
    merchant = models.CharField(max_length=32, blank=True, choices=Merchant, db_default="")
    branch = models.CharField(max_length=255, blank=True, db_default="")
    merchant_source = models.CharField(max_length=8, blank=True, choices=ParseSource, db_default="")
    gmail_sender = models.EmailField(blank=True, db_default="")
    receipt_number = models.CharField(max_length=80, blank=True)
    filename = models.CharField(max_length=255)
    pdf = models.BinaryField()
    has_pdf = models.BooleanField(default=True)
    content_hash = models.CharField(max_length=64)
    assisted_source_id = models.CharField(max_length=255, null=True, blank=True)
    assisted_text_hash = models.CharField(max_length=64, blank=True)
    original_text = models.TextField(blank=True)
    parse_source = models.CharField(max_length=8, choices=ParseSource, default=ParseSource.PDF)
    parser_version = models.PositiveIntegerField(default=0)
    imported_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(rating__range=(1, 5)), name="receipt_rating_stars"),
            models.UniqueConstraint(fields=["owner", "content_hash"], name="receipt_owner_hash_unique"),
            models.UniqueConstraint(
                fields=["owner", "assisted_source_id"], name="receipt_assisted_source_unique"
            ),
        ]
        indexes = [
            models.Index(fields=["owner", "status", "purchase_date"], name="receipt_month_idx"),
            models.Index(fields=["owner", "receipt_number"], name="receipt_number_idx"),
        ]

    @property
    def is_restaurant(self):
        return self.merchant in {self.Merchant.COLOSSEO, self.Merchant.FISCHERWIRT, self.Merchant.DORFWIRT} or (
            self.restaurant_id is not None and self.restaurant.owner_id == self.owner_id
        )

    @property
    def reconciled(self):
        return (
            self.status == self.Status.CONFIRMED
            and self.total is not None
            and self.lines.aggregate(value=Sum("amount"))["value"] == self.total
        )


class ReceiptScan(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Offen"
        COMPLETED = "completed", "Verarbeitet"
        DISCARDED = "discarded", "Verworfen"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    capture_id = models.UUIDField()
    status = models.CharField(max_length=9, choices=Status, default=Status.PENDING)
    receipt = models.ForeignKey(Receipt, null=True, blank=True, on_delete=models.SET_NULL, related_name="scans")
    created_at = models.DateTimeField(auto_now_add=True)
    page_count = models.PositiveSmallIntegerField()
    payload_digest = models.CharField(max_length=64)
    transcription_digest = models.CharField(max_length=64, blank=True, db_default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "capture_id"], name="receipt_scan_owner_capture_unique"),
            models.CheckConstraint(condition=models.Q(page_count__range=(1, 6)), name="receipt_scan_page_count"),
            models.CheckConstraint(
                condition=models.Q(status__in=("pending", "completed", "discarded"))
                & (models.Q(receipt__isnull=True) | models.Q(status="completed")),
                name="receipt_scan_status_receipt",
            ),
        ]
        indexes = [
            models.Index(fields=["owner", "-id"], name="receipt_scan_owner_latest_idx"),
            models.Index(fields=["owner", "payload_digest"], name="receipt_scan_owner_payload_idx"),
        ]


class ReceiptScanPage(models.Model):
    scan = models.ForeignKey(ReceiptScan, on_delete=models.CASCADE, related_name="pages")
    position = models.PositiveSmallIntegerField()
    image = models.BinaryField()
    width = models.PositiveSmallIntegerField()
    height = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["scan", "position"], name="receipt_scan_page_position_unique"),
            models.CheckConstraint(condition=models.Q(position__range=(1, 6)), name="receipt_scan_page_position"),
        ]


class Product(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField(max_length=255)
    variant = models.CharField(max_length=120, blank=True)

    def __str__(self):
        return f"{self.name} ({self.variant})" if self.variant else self.name


class ProductAlias(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    merchant = models.CharField(max_length=32, blank=True, choices=Receipt.Merchant, db_default="")
    description = models.CharField(max_length=255)
    quantity_unit = models.CharField(max_length=6)
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="aliases")
    confirmed = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "merchant", "description", "quantity_unit"],
                name="product_merchant_alias_unique",
            ),
        ]


class ReceiptLine(models.Model):
    class Kind(models.TextChoices):
        PRODUCT = "product", "Ware"
        DISCOUNT = "discount", "Rabatt"
        DEPOSIT = "deposit", "Pfand"
        RETURN = "return", "Rückgabe"

    receipt = models.ForeignKey(Receipt, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveIntegerField()
    kind = models.CharField(max_length=8, choices=Kind)
    description = models.CharField(max_length=255)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    quantity = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    quantity_unit = models.CharField(max_length=6, blank=True)
    unit_price = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    pack_size = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    pack_unit = models.CharField(max_length=6, blank=True)
    product = models.ForeignKey(
        Product, on_delete=models.SET_NULL, null=True, blank=True, related_name="lines"
    )
    source_text = models.TextField()
    source_start = models.PositiveIntegerField(default=0)
    source_end = models.PositiveIntegerField(default=0)
    discounted = models.BooleanField(default=False)
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    manual_assignment = models.BooleanField(default=False)
    is_main_dish = models.BooleanField(default=False, db_default=False)
    rating = models.PositiveSmallIntegerField(null=True, blank=True)
    rating_comment = models.TextField(null=True, blank=True)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.CheckConstraint(condition=models.Q(rating__range=(1, 5)), name="dish_rating_stars"),
            models.UniqueConstraint(fields=["receipt", "position"], name="receipt_line_position_unique"),
        ]

    @property
    def effective_amount(self):
        return self.amount + self.discount_amount

    @property
    def price_per_pack(self):
        if self.kind == self.Kind.PRODUCT and self.quantity_unit == "St" and self.quantity:
            return self.amount / self.quantity
        return None

    @property
    def normalized_unit(self):
        if self.kind != self.Kind.PRODUCT:
            return ""
        if self.quantity_unit in {"kg", "l"}:
            return self.quantity_unit
        if self.pack_size:
            return {"g": "kg", "kg": "kg", "ml": "l", "l": "l", "St": "St"}.get(
                self.pack_unit, ""
            )
        return ""

    @property
    def normalized_unit_price(self):
        if self.normalized_unit and self.quantity_unit in {"kg", "l"} and self.quantity:
            return self.amount / self.quantity
        per_pack = self.price_per_pack
        if self.normalized_unit and per_pack is not None:
            divisor = Decimal("1000") if self.pack_unit in {"g", "ml"} else Decimal("1")
            return per_pack * divisor / self.pack_size
        return None


class PaybackMessage(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    message_id = models.CharField(max_length=64)
    received_at = models.DateTimeField()
    points = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "message_id"], name="payback_owner_message"),
        ]


class GmailConnection(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    mailbox = models.EmailField()
    encrypted_credentials = models.BinaryField()
    last_success = models.DateTimeField(null=True, blank=True)
    payback_points = models.PositiveIntegerField(null=True, blank=True)
    payback_received = models.DateTimeField(null=True, blank=True)
    cursor = models.DateTimeField(null=True, blank=True)


class GmailAttachment(models.Model):
    connection = models.ForeignKey(GmailConnection, on_delete=models.CASCADE)
    message_id = models.CharField(max_length=64)
    part_id = models.CharField(max_length=120)
    attachment_id = models.TextField(blank=True)
    receipt = models.ForeignKey(Receipt, null=True, blank=True, on_delete=models.CASCADE)
    rejection = models.CharField(max_length=100, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "message_id", "part_id"], name="gmail_attachment_unique"
            ),
        ]


class GmailProcessedMessage(models.Model):
    connection = models.ForeignKey(GmailConnection, on_delete=models.CASCADE)
    message_id = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "message_id"], name="gmail_processed_message_unique"
            ),
        ]


class AmbiguousGmailSource(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    source_id = models.CharField(max_length=255)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "source_id"], name="gmail_ambiguous_source_unique"
            ),
        ]
