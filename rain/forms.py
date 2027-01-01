from datetime import timedelta

from django import forms
from django.utils import timezone

from .models import SNOW_SWITCH, Measurement


class MeasurementForm(forms.ModelForm):
    # Grenze der Annahmestelle, sie gilt auch ohne eingeschaltete Übertragung.
    note = forms.CharField(label="Bemerkung", required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 2}))

    class Meta:
        model = Measurement
        fields = ("amount", "measured_at", "snow_depth", "snow_cover", "new_snow", "note")
        help_texts = {
            "measured_at": "Die Menge zählt für den Tag vor der Messung.",
            "snow_depth": "Zählt für den Tag der Messung. Leer lassen, wenn nicht gemessen.",
        }
        widgets = {
            "measured_at": forms.DateTimeInput(format="%Y-%m-%dT%H:%M:%S", attrs={"type": "datetime-local", "step": "1"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.new_snow is None:
            del self.fields["new_snow"]
        # Als Textfeld nimmt die Eingabe Komma und Punkt an.
        for name in ("amount", "snow_depth", "new_snow"):
            if field := self.fields.get(name):
                field.localize = True
                field.widget = forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off"})
                field.widget.is_localized = True

    def clean_measured_at(self):
        at = self.cleaned_data["measured_at"]
        # Dieselben Grenzen wie die Annahmestelle.
        if timezone.localtime(at).year < 2022 or at > timezone.now() + timedelta(hours=1):
            raise forms.ValidationError("Bitte das Datum prüfen.")
        others = Measurement.objects.visible(self.instance.owner).filter(measured_at=at)
        if others.exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Für diesen Zeitpunkt gibt es bereits eine Messung.")
        return at

    def clean(self):
        data = super().clean()
        if data.get("snow_depth"):
            data["snow_cover"] = True
        elif data.get("snow_cover") and data.get("measured_at") and timezone.localdate(data["measured_at"]) < SNOW_SWITCH:
            # Die Wetterseite kennt für diese Zeit nur eine Höhe, kein Kennzeichen.
            self.add_error("snow_depth", "Für Messungen vor Juli 2023 bitte die Schneehöhe angeben.")
        return data
