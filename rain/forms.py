from datetime import timedelta

from django import forms
from django.utils import timezone

from .models import Measurement


class MeasurementForm(forms.ModelForm):
    class Meta:
        model = Measurement
        fields = ("amount", "measured_at", "note")
        help_texts = {"measured_at": "Die Menge zählt für den Tag vor der Messung."}
        widgets = {
            "measured_at": forms.DateTimeInput(format="%Y-%m-%dT%H:%M:%S", attrs={"type": "datetime-local", "step": "1"}),
            "note": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Als Textfeld nimmt die Eingabe Komma und Punkt an.
        amount = self.fields["amount"]
        amount.localize = True
        amount.widget = forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off"})
        amount.widget.is_localized = True

    def clean_measured_at(self):
        at = self.cleaned_data["measured_at"]
        if at.year < 1990 or at > timezone.now() + timedelta(days=1):
            raise forms.ValidationError("Bitte das Datum prüfen.")
        others = Measurement.objects.filter(owner=self.instance.owner, measured_at=at)
        if others.exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Für diesen Zeitpunkt gibt es bereits eine Messung.")
        return at
