from django import forms
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import Dish, LunchEntry, normalize_line_endings


class LunchEntryForm(forms.ModelForm):
    duplicate_date_message = "Für dieses Datum gibt es bereits einen Eintrag."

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

    def conflicting_entry(self, date):
        return LunchEntry.objects.filter(owner_id=self.instance.owner_id, date=date).exclude(pk=self.instance.pk)

    def save(self, commit=True, *, save_dish=False):
        entry = super().save(commit=False)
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
