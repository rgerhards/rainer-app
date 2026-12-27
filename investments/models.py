"""Geldanlagen: Banken, Depots/Verträge, Anlagen, Stichtagswerte und Buchungen.

Banken, Depots und Anlagen gehören einem Konto (``owner``). Werte, Buchungen und Nachkäufe
erben den Eigentümer über ihre Anlage. Eine Depotfreigabe gibt einem anderen
Konto Lesezugriff auf genau dieses Depot. Börsenkurse sind über die ISIN
zugeordnet.
"""
import re
from datetime import date

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

MONEY = {"max_digits": 14, "decimal_places": 2}


class EntryDateStatus(models.TextChoices):
    UNKNOWN = "unknown", "unbekannt"
    ESTIMATED = "estimated", "geschätzt"
    CONFIRMED = "confirmed", "belegt"


PURCHASE_DATE_STATUS_ERROR = (
    "Für ein geschätztes oder belegtes Datum gib ein Datum an. Wähle sonst „unbekannt“ und lass das Datum frei."
)


def validate_purchase_date(value):
    if value > timezone.localdate():
        raise ValidationError("Das Datum darf nicht in der Zukunft liegen.")


def validate_isin(value):
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", value):
        raise ValidationError("Eine ISIN besteht aus 2 Buchstaben, 9 Zeichen und einer Prüfziffer.")
    digits = "".join(str(int(char, 36)) for char in value)
    total = 0
    for index, char in enumerate(reversed(digits)):
        number = int(char) * (2 if index % 2 else 1)
        total += number // 10 + number % 10
    if total % 10:
        raise ValidationError("Die Prüfziffer der ISIN stimmt nicht.")


class Institution(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField("Name", max_length=120)
    notes = models.TextField("Notizen", blank=True)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [models.UniqueConstraint(fields=["owner", "name"], name="investments_institution_owner_name")]

    def __str__(self):
        return self.name


class Depot(models.Model):
    class Kind(models.TextChoices):
        DEPOT = "depot", "Wertpapierdepot"
        SAVINGS = "savings", "Sparkonto / Tagesgeld"
        CONTRACT = "contract", "Sparvertrag / Bausparvertrag"
        MANAGED = "managed", "Vermögensverwaltung"
        PENSION = "pension", "Versicherung / Altersvorsorge"
        OTHER = "other", "Sonstiges"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    institution = models.ForeignKey(Institution, on_delete=models.PROTECT, related_name="accounts",
                                    verbose_name="Bank")
    name = models.CharField("Bezeichnung", max_length=120)
    holder_name = models.CharField("Depotinhaber", max_length=160, blank=True, db_default="")
    joint = models.BooleanField("Gemeinsames Eigentum", default=False, db_default=False,
                                help_text="Beteiligte unter Depotinhaber eintragen. Das erteilt keine Leserechte.")
    kind = models.CharField("Art", max_length=10, choices=Kind, default=Kind.DEPOT)
    notes = models.TextField("Notizen", blank=True)
    closed_on = models.DateField("Aufgelöst am", null=True, blank=True)

    class Meta:
        ordering = ["institution__name", "name", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["institution", "name"], name="investments_account_institution_name"),
        ]

    def __str__(self):
        return f"{self.institution.name} · {self.name}"


class DepotShare(models.Model):
    depot = models.ForeignKey(Depot, on_delete=models.CASCADE, related_name="shares")
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                  related_name="received_depot_shares")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["depot", "recipient"], name="investments_share_depot_recipient"),
        ]


class Asset(models.Model):
    class AssetClass(models.TextChoices):
        STOCK = "stock", "Aktie"
        ETF = "etf", "ETF"
        FUND = "fund", "Investmentfonds"
        MANAGED = "managed", "Gemanagter Fonds / Vermögensverwaltung"
        BOND = "bond", "Anleihe"
        SAVINGS = "savings", "Sparvertrag"
        CASH = "cash", "Tagesgeld / Festgeld"
        OTHER = "other", "Sonstiges"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    account = models.ForeignKey(Depot, on_delete=models.CASCADE, related_name="assets",
                                verbose_name="Depot oder Vertrag")
    name = models.CharField("Bezeichnung", max_length=160)
    asset_class = models.CharField("Anlageklasse", max_length=10, choices=AssetClass, default=AssetClass.ETF)
    entry_estimated = models.BooleanField("Einstand geschätzt", default=False, db_default=False)
    entry_price = models.DecimalField("Einstand je Stück in € (optional)", max_digits=18, decimal_places=6,
                                      null=True, blank=True, validators=[MinValueValidator(0)])
    entry_total = models.DecimalField("Einstand gesamt in € (optional)", null=True, blank=True,
                                      validators=[MinValueValidator(0)], **MONEY)
    entry_date = models.DateField("Einstandsdatum (optional)", null=True, blank=True,
                                  validators=[validate_purchase_date])
    entry_date_status = models.CharField("Status des Einstandsdatums", max_length=9, choices=EntryDateStatus,
                                         default=EntryDateStatus.UNKNOWN, db_default=EntryDateStatus.UNKNOWN)
    isin = models.CharField("ISIN (optional)", max_length=12, blank=True, validators=[validate_isin])
    monthly_rate = models.DecimalField("Monatliche Sparrate (optional)", null=True, blank=True,
                                       validators=[MinValueValidator(0)], **MONEY)
    notes = models.TextField("Notizen", blank=True)
    closed_on = models.DateField("Aufgelöst am", null=True, blank=True,
                                 help_text="Ab diesem Tag zählt die Anlage mit 0 €.")

    class Meta:
        ordering = ["account__institution__name", "account__name", "name", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["account", "name"], name="investments_asset_account_name"),
            models.CheckConstraint(
                condition=Q(entry_date__isnull=True, entry_date_status=EntryDateStatus.UNKNOWN)
                | Q(entry_date__isnull=False, entry_date_status__in=[EntryDateStatus.ESTIMATED, EntryDateStatus.CONFIRMED]),
                name="investments_asset_entry_date_status",
                violation_error_message=PURCHASE_DATE_STATUS_ERROR,
            ),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        if self.pk and isinstance(self.entry_date, date) and self.additional_purchases.filter(
            date__lt=self.entry_date
        ).exists():
            raise ValidationError({"entry_date": "Das Einstandsdatum darf nicht nach einem Nachkauf liegen."})


class AdditionalPurchase(models.Model):
    """Ein weiterer Kaufzeitpunkt ohne Buchungsbetrag."""

    asset = models.ForeignKey(Asset, on_delete=models.CASCADE, related_name="additional_purchases")
    date = models.DateField("Kaufdatum (optional)", null=True, blank=True, validators=[validate_purchase_date])
    date_status = models.CharField("Status des Kaufdatums", max_length=9, choices=EntryDateStatus,
                                   default=EntryDateStatus.UNKNOWN, db_default=EntryDateStatus.UNKNOWN)

    class Meta:
        ordering = [models.F("date").asc(nulls_last=True), "pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(date__isnull=True, date_status=EntryDateStatus.UNKNOWN)
                | Q(date__isnull=False, date_status__in=[EntryDateStatus.ESTIMATED, EntryDateStatus.CONFIRMED]),
                name="investments_purchase_date_status",
                violation_error_message=PURCHASE_DATE_STATUS_ERROR,
            ),
        ]

    def clean(self):
        if self.asset_id and isinstance(self.date, date) and self.asset.entry_date and self.date < self.asset.entry_date:
            raise ValidationError({"date": "Das Kaufdatum darf nicht vor dem Einstandsdatum liegen."})


class ImportRun(models.Model):
    class Channel(models.TextChoices):
        WEB = "web", "Datei-Upload"
        AGENT = "agent", "Agent-Schnittstelle"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    channel = models.CharField(max_length=5, choices=Channel)
    token = models.ForeignKey("core.AgentToken", null=True, blank=True, on_delete=models.SET_NULL)
    source = models.CharField(max_length=160, blank=True)
    summary = models.JSONField(default=dict)

    class Meta:
        ordering = ["-created_at", "-pk"]


class MarketPrice(models.Model):
    """Unbereinigter Xetra-Schlusskurs in Euro."""

    isin = models.CharField("ISIN", max_length=12, validators=[validate_isin])
    date = models.DateField("Handelstag")
    close = models.DecimalField("Schlusskurs in €", max_digits=18, decimal_places=8)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["isin", "date"], name="investments_marketprice_isin_date"),
            models.CheckConstraint(condition=Q(close__gt=0), name="investments_marketprice_positive"),
        ]


class Valuation(models.Model):
    asset = models.ForeignKey(Asset, on_delete=models.CASCADE, related_name="valuations")
    date = models.DateField("Stichtag")
    value = models.DecimalField("Wert in €", validators=[MinValueValidator(0)], **MONEY)
    quantity = models.DecimalField("Stück (optional)", max_digits=18, decimal_places=6, null=True, blank=True)
    source = models.CharField("Quelle (optional)", max_length=160, blank=True)
    import_run = models.ForeignKey(ImportRun, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="valuations")

    class Meta:
        ordering = ["-date", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["asset", "date"], name="investments_valuation_asset_date"),
            models.CheckConstraint(condition=Q(value__gte=0), name="investments_valuation_not_negative"),
        ]


class Transaction(models.Model):
    class Kind(models.TextChoices):
        DEPOSIT = "deposit", "Einzahlung / Kauf"
        WITHDRAWAL = "withdrawal", "Auszahlung / Verkauf"
        INCOME = "income", "Ausgezahlter Ertrag (Dividende, Zinsen)"
        FEE = "fee", "Separat bezahlte Gebühr"

    INVESTED_SIGN = {Kind.DEPOSIT: 1, Kind.WITHDRAWAL: -1, Kind.INCOME: 0, Kind.FEE: 1}

    asset = models.ForeignKey(Asset, on_delete=models.CASCADE, related_name="transactions")
    date = models.DateField("Datum")
    kind = models.CharField("Art", max_length=10, choices=Kind, default=Kind.DEPOSIT)
    amount = models.DecimalField("Betrag in €", validators=[MinValueValidator(0)], **MONEY)
    note = models.CharField("Notiz (optional)", max_length=200, blank=True)
    reference = models.CharField("Referenz (optional)", max_length=120, blank=True,
                                 help_text="Eindeutige Kennung aus dem Kontoauszug, verhindert Doppelimporte.")
    source = models.CharField("Quelle (optional)", max_length=160, blank=True)
    import_run = models.ForeignKey(ImportRun, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="transactions")

    class Meta:
        ordering = ["-date", "-pk"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gte=0), name="investments_transaction_not_negative"),
            models.UniqueConstraint(fields=["asset", "reference"], condition=~Q(reference=""),
                                    name="investments_transaction_asset_reference"),
        ]
