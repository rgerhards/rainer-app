from uuid import uuid4

from django import forms
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.images import ACCEPT

from .images import normalize_dish_photo
from .models import DeparturePreferences, Dish, LunchEntry, normalize_line_endings


class DeparturePreferencesForm(forms.ModelForm):
    duration_minutes = forms.TypedChoiceField(
        label="Dauer",
        choices=[
            (minutes, f"{minutes} Minute" if minutes == 1 else f"{minutes} Minuten")
            for minutes in range(
                DeparturePreferences.MIN_DURATION_MINUTES, DeparturePreferences.MAX_DURATION_MINUTES + 1,
            )
        ],
        coerce=int,
    )

    class Meta:
        model = DeparturePreferences
        fields = ["enabled", "duration_minutes", "interval_seconds"]
        labels = {
            "enabled": "Abfahrtsphase aktivieren",
            "interval_seconds": "Messintervall",
        }


class LunchEntryForm(forms.ModelForm):
    duplicate_date_message = "Für dieses Datum gibt es bereits einen Eintrag."
    upload = forms.FileField(
        label="Foto (optional)", required=False,
        widget=forms.FileInput(attrs={"accept": ACCEPT}),
        help_text="JPEG, PNG oder WebP, höchstens 12 MB.",
    )
    remove_photo = forms.BooleanField(label="Vorhandenes Foto entfernen", required=False)
    revision = forms.UUIDField(widget=forms.HiddenInput, required=False)

    class Meta:
        model = LunchEntry
        fields = ["date", "meal", "comment"]
        labels = {
            "date": "Datum",
            "meal": "Was gab es zum Mittagessen?",
            "comment": "Kommentar (optional)",
        }
        widgets = {
            "date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "meal": forms.Textarea(attrs={"rows": 3}),
            "comment": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.today = timezone.localdate()
        self.fields["date"].widget.attrs["max"] = self.today.isoformat()
        self.fields["meal"].strip = False
        self.duplicate_entry = None
        self._original_meal = self.instance.meal
        self._original_dish_id = self.instance.dish_id
        self.has_photo = bool(self.instance.photo)
        if not self.has_photo:
            del self.fields["remove_photo"]
        if self.instance.pk is None:
            del self.fields["revision"]
        else:
            self.initial["revision"] = self.instance.version

    @property
    def dishes(self):
        return Dish.objects.filter(owner_id=self.instance.owner_id)

    @property
    def dish_names(self):
        return self.dishes.values_list("name", flat=True)

    def clean_date(self):
        date = self.cleaned_data["date"]
        if date > self.today:
            raise forms.ValidationError("Das Datum darf nicht in der Zukunft liegen.")
        self.duplicate_entry = self.conflicting_entry(date).first()
        if self.duplicate_entry is not None:
            raise forms.ValidationError(self.duplicate_date_message)
        return date

    def clean_meal(self):
        meal = self.cleaned_data["meal"]
        if not meal.strip():
            raise forms.ValidationError("Gib ein, was es zum Mittagessen gab.")
        if normalize_line_endings(meal) == normalize_line_endings(self._original_meal):
            return self._original_meal
        return meal

    def clean_upload(self):
        upload = self.cleaned_data["upload"]
        return normalize_dish_photo(upload) if upload else None

    def clean(self):
        data = super().clean()
        revision = data.get("revision")
        if revision is not None and revision != self.instance.version:
            self.add_error(None, "Der Eintrag wurde inzwischen geändert. Lade ihn vor dem Speichern neu.")
        if data.get("upload") and data.get("remove_photo"):
            self.add_error("remove_photo", "Wähle ein neues Foto oder entferne das vorhandene.")
        return data

    def conflicting_entry(self, date):
        return LunchEntry.objects.filter(owner_id=self.instance.owner_id, date=date).exclude(pk=self.instance.pk)

    def save(self, commit=True, *, save_dish=False):
        entry = super().save(commit=False)
        entry.version = uuid4()
        if self.cleaned_data["upload"] or self.cleaned_data.get("remove_photo"):
            entry.photo = self.cleaned_data["upload"]
        dish_ids = self.dishes.values_list("pk", flat=True)
        original_dish_id = None
        if self._original_dish_id and entry.meal == self._original_meal:
            original_dish_id = dish_ids.filter(pk=self._original_dish_id).first()
        name_key = Dish.key_for_name(entry.meal)
        entry.dish_id = original_dish_id or dish_ids.filter(name_key=name_key).first()
        if commit:
            with transaction.atomic():
                if save_dish and entry.dish_id is None:
                    entry.dish, _ = Dish.objects.get_or_create(
                        owner_id=entry.owner_id,
                        name_key=name_key,
                        defaults={"name": entry.meal},
                    )
                entry.save()
                self.save_m2m()
        return entry

    def save_if_valid(self, *, save_dish=False):
        if not self.is_valid():
            return False
        date = self.cleaned_data["date"]
        try:
            self.save(save_dish=save_dish)
        except IntegrityError:
            self.duplicate_entry = self.conflicting_entry(date).first()
            if self.duplicate_entry is None:
                raise
            self.add_error("date", self.duplicate_date_message)
            return False
        return True
