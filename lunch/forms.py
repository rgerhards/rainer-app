from django import forms
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import LunchEntry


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
        return meal

    def conflicting_entry(self, date):
        return LunchEntry.objects.filter(owner_id=self.instance.owner_id, date=date).exclude(pk=self.instance.pk)

    def save_if_valid(self):
        if not self.is_valid():
            return False
        date = self.cleaned_data["date"]
        try:
            with transaction.atomic():
                self.save()
        except IntegrityError:
            self.duplicate_entry = self.conflicting_entry(date).first()
            if self.duplicate_entry is None:
                raise
            self.add_error("date", self.duplicate_date_message)
            return False
        return True
