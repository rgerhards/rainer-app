import calendar

from django import forms
from django.contrib.auth import get_user_model
from django.utils import timezone

from core.branding import APP_NAME

from . import access
from .importer import MAX_BYTES
from .models import AdditionalPurchase, Asset, Depot, EntryDateStatus, Institution, Transaction, Valuation

DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
MONEY = {"inputmode": "decimal", "step": "0.01", "min": "0"}
DATE_STATUS_HELP = "Wähle „geschätzt“ oder „belegt“, wenn du ein Datum angibst. Bei „unbekannt“ bleibt das Datum frei."


class OwnedForm(forms.ModelForm):
    """ModelForm mit festem Eigentümer; Auswahllisten zeigen nur eigene Objekte."""

    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        if hasattr(self.instance, "owner_id") and not self.instance.owner_id:
            self.instance.owner = user


class InstitutionForm(OwnedForm):
    class Meta:
        model = Institution
        fields = ["name", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if access.institutions(self.user).filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Diese Bank ist bereits angelegt.")
        return name


class DepotForm(OwnedForm):
    class Meta:
        model = Depot
        fields = ["institution", "name", "holder_name", "joint", "kind", "closed_on", "notes"]
        widgets = {"closed_on": DATE, "notes": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["institution"].queryset = access.institutions(self.user)
        self.fields["institution"].empty_label = None


class DepotShareForm(forms.Form):
    username = forms.CharField(label="Benutzername", max_length=150)

    def __init__(self, *args, owner, **kwargs):
        self.owner = owner
        super().__init__(*args, **kwargs)

    def clean_username(self):
        recipient = get_user_model().objects.filter(
            username=self.cleaned_data["username"], is_active=True, account__emergency=False,
        ).exclude(pk=self.owner.pk).first()
        if recipient is None:
            raise forms.ValidationError(f"Gib den Benutzernamen eines anderen aktiven {APP_NAME}-Kontos ein.")
        return recipient


class AssetForm(OwnedForm):
    class Meta:
        model = Asset
        fields = ["account", "name", "asset_class", "isin", "entry_price", "entry_total",
                  "entry_estimated", "entry_date", "entry_date_status", "monthly_rate", "closed_on", "notes"]
        widgets = {
            "entry_date": DATE, "closed_on": DATE, "notes": forms.Textarea(attrs={"rows": 3}),
            "entry_price": forms.NumberInput(attrs={**MONEY, "step": "any"}),
            "entry_total": forms.NumberInput(attrs=MONEY),
            "monthly_rate": forms.NumberInput(attrs=MONEY),
            "isin": forms.TextInput(attrs={"autocapitalize": "characters", "spellcheck": "false"}),
        }
        help_texts = {"entry_date_status": DATE_STATUS_HELP}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = access.depots(self.user)
        self.fields["account"].empty_label = None

        self.fields["entry_price"].help_text = "Durchschnittspreis für den aktuellen Bestand. Alternativ den Gesamtbetrag angeben."
        self.fields["entry_estimated"].label = "Einstandsbetrag geschätzt"
        self.fields["entry_total"].help_text = "Für den aktuellen Bestand. Bei Käufen und Verkäufen bitte aktualisieren."
        self.fields["entry_date_status"].required = False

    def clean(self):
        data = super().clean()
        if self.add_prefix("entry_date") not in self.data and self.add_prefix("entry_date_status") not in self.data:
            data["entry_date"] = self.instance.entry_date
            data["entry_date_status"] = self.instance.entry_date_status
        elif "entry_date_status" in data and not data["entry_date_status"]:
            data["entry_date_status"] = EntryDateStatus.UNKNOWN
        if data.get("entry_price") is not None and data.get("entry_total") is not None:
            self.add_error("entry_total", "Bitte nur den Stückpreis oder den Gesamtbetrag eingeben.")
        elif data.get("entry_estimated") and data.get("entry_price") is None and data.get("entry_total") is None:
            self.add_error("entry_estimated", "Bitte einen Einstand angeben oder die Markierung entfernen.")
        return data

    def clean_isin(self):
        return self.cleaned_data["isin"].strip().upper()


class AdditionalPurchaseForm(forms.ModelForm):
    class Meta:
        model = AdditionalPurchase
        fields = ["date", "date_status"]
        widgets = {"date": DATE}
        help_texts = {"date_status": DATE_STATUS_HELP}

    def __init__(self, *args, asset, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.asset = asset


class ValuationForm(forms.ModelForm):
    class Meta:
        model = Valuation
        fields = ["date", "value", "quantity", "source"]
        widgets = {"date": DATE, "value": forms.NumberInput(attrs=MONEY),
                   "quantity": forms.NumberInput(attrs={"inputmode": "decimal", "step": "any", "min": "0"})}

    def __init__(self, *args, asset, **kwargs):
        self.asset = asset
        super().__init__(*args, **kwargs)
        self.instance.asset = asset
        if not self.instance.pk:
            self.initial.setdefault("date", timezone.localdate())

    def clean_date(self):
        day = self.cleaned_data["date"]
        if day > timezone.localdate():
            raise forms.ValidationError("Der Stichtag darf nicht in der Zukunft liegen.")
        if Valuation.objects.filter(asset=self.asset, date=day).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Für diesen Tag gibt es bereits einen Wert.")
        return day


def add_months(day, months):
    month_index = day.month - 1 + months
    year, month = day.year + month_index // 12, month_index % 12 + 1
    return day.replace(year=year, month=month, day=min(day.day, calendar.monthrange(year, month)[1]))


class TransactionForm(forms.ModelForm):
    repeat_until = forms.DateField(
        label="Monatlich wiederholen bis (optional)", required=False, widget=DATE,
        help_text="Für Sparpläne: legt bis zu diesem Datum je Monat eine gleiche Buchung an.",
    )

    class Meta:
        model = Transaction
        fields = ["date", "kind", "amount", "note", "reference"]
        widgets = {"date": DATE, "amount": forms.NumberInput(attrs=MONEY)}

    def __init__(self, *args, asset, **kwargs):
        self.asset = asset
        super().__init__(*args, **kwargs)
        self.instance.asset = asset
        if self.instance.pk:
            del self.fields["repeat_until"]
        else:
            self.initial.setdefault("date", timezone.localdate())
            if asset.monthly_rate:
                self.initial.setdefault("amount", asset.monthly_rate)

    def clean_reference(self):
        reference = self.cleaned_data["reference"].strip()
        if reference and Transaction.objects.filter(asset=self.asset, reference=reference).exclude(
                pk=self.instance.pk).exists():
            raise forms.ValidationError("Diese Referenz ist bei der Anlage schon vorhanden.")
        return reference

    def clean(self):
        cleaned = super().clean()
        day, until = cleaned.get("date"), cleaned.get("repeat_until")
        today = timezone.localdate()
        if day and day > today:
            self.add_error("date", "Das Datum darf nicht in der Zukunft liegen.")
        if day and until:
            if until <= day:
                self.add_error("repeat_until", "Das Enddatum muss nach dem ersten Datum liegen.")
            elif until > today:
                self.add_error("repeat_until", "Künftige Raten bitte erst bei Ausführung erfassen.")
            elif self.repeat_dates(day, until)[600:]:
                self.add_error("repeat_until", "Höchstens 50 Jahre auf einmal.")
            elif cleaned.get("reference"):
                self.add_error("reference", "Wiederholte Buchungen können keine gemeinsame Referenz haben.")
        return cleaned

    @staticmethod
    def repeat_dates(first, until):
        dates, months = [], 0
        while (day := add_months(first, months)) <= until and len(dates) <= 600:
            dates.append(day)
            months += 1
        return dates

    def save_all(self):
        until = self.cleaned_data.get("repeat_until")
        if not until:
            return [self.save()]
        created = []
        for day in self.repeat_dates(self.cleaned_data["date"], until):
            exists = Transaction.objects.filter(asset=self.asset, date=day, kind=self.cleaned_data["kind"],
                                                amount=self.cleaned_data["amount"]).exists()
            if not exists:
                created.append(Transaction.objects.create(
                    asset=self.asset, date=day, kind=self.cleaned_data["kind"], amount=self.cleaned_data["amount"],
                    note=self.cleaned_data["note"],
                ))
        return created


class BulkValuationForm(forms.Form):
    """Ein Stichtag, je offener Anlage ein optionales Wertfeld, bei Stücknotierung mit Stückzahl."""

    date = forms.DateField(label="Stichtag", widget=DATE)
    source = forms.CharField(label="Quelle (optional)", max_length=160, required=False,
                             help_text="Zum Beispiel „Depotauszug 12/2026“.")

    def __init__(self, *args, assets, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial.setdefault("date", timezone.localdate())
        self.assets = list(assets)
        for asset in self.assets:
            self.fields[f"asset_{asset.pk}"] = forms.DecimalField(
                label=asset.name, required=False, min_value=0, max_digits=14, decimal_places=2,
                widget=forms.NumberInput(attrs=MONEY),
            )
            if asset.last_quantity is not None or asset.entry_price is not None:
                self.fields[f"quantity_{asset.pk}"] = forms.DecimalField(
                    label="Stück", required=False, min_value=0, max_digits=18, decimal_places=6,
                    initial=None if asset.last_quantity is None else format(asset.last_quantity.normalize(), "f"),
                    widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "any", "min": "0"}),
                )

    def clean_date(self):
        day = self.cleaned_data["date"]
        if day > timezone.localdate():
            raise forms.ValidationError("Der Stichtag darf nicht in der Zukunft liegen.")
        return day

    def rows(self):
        return [
            (asset, self[f"asset_{asset.pk}"],
             self[f"quantity_{asset.pk}"] if f"quantity_{asset.pk}" in self.fields else None)
            for asset in self.assets
        ]

    def entered(self):
        return [(asset, self.cleaned_data[f"asset_{asset.pk}"], self.cleaned_data.get(f"quantity_{asset.pk}"))
                for asset in self.assets if self.cleaned_data.get(f"asset_{asset.pk}") is not None]


class ImportForm(forms.Form):
    upload = forms.FileField(label="CSV- oder JSON-Datei", widget=forms.FileInput(
        attrs={"accept": ".csv,.json,text/csv,application/json"}))
    overwrite = forms.BooleanField(label="Abweichende vorhandene Stichtagswerte überschreiben", required=False)
    dry_run = forms.BooleanField(label="Nur prüfen, nichts speichern", required=False, initial=True)

    def clean_upload(self):
        upload = self.cleaned_data["upload"]
        if upload.size > MAX_BYTES:
            raise forms.ValidationError("Die Datei ist größer als 2 MB.")
        return upload
