from datetime import timedelta

from django import forms
from django.utils import timezone

from .models import Reading, WaterMeter


class ReadingForm(forms.ModelForm):
    meter_changed = forms.BooleanField(
        label="Zählerstand stimmt trotzdem, etwa nach einem Zählerwechsel", required=False,
    )

    class Meta:
        model = Reading
        fields = ("measured_at", "value", "pool", "cistern", "watering", "note")
        widgets = {
            "measured_at": forms.DateTimeInput(format="%Y-%m-%dT%H:%M:%S", attrs={"type": "datetime-local", "step": "1"}),
            "note": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Als Textfeld nimmt die Eingabe Komma und Punkt an.
        value = self.fields["value"]
        value.localize = True
        value.widget = forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off"})
        value.widget.is_localized = True
        self.needs_confirmation = False

    def clean_measured_at(self):
        at = self.cleaned_data["measured_at"]
        if at.year < 1990 or at > timezone.now() + timedelta(days=1):
            raise forms.ValidationError("Bitte das Datum prüfen.")
        return at

    def clean(self):
        data = super().clean()
        at, value = data.get("measured_at"), data.get("value")
        if at is None or value is None:
            return data
        others = Reading.objects.filter(owner=self.instance.owner).exclude(pk=self.instance.pk)
        if others.filter(measured_at=at).exists():
            self.add_error("measured_at", "Für diesen Zeitpunkt gibt es bereits eine Ablesung.")
        self.instance.meter = WaterMeter.for_time(self.instance.owner, at)
        others = others.filter(meter_id=self.instance.meter_id)
        before = others.filter(measured_at__lt=at).order_by("-measured_at").first()
        after = others.filter(measured_at__gt=at).order_by("measured_at").first()
        problem = None
        if before and value < before.value:
            problem = ("niedriger als die vorige", before)
        elif after and value > after.value:
            problem = ("höher als die folgende", after)
        if problem:
            self.needs_confirmation = True
            if not data.get("meter_changed"):
                text, other = problem
                self.add_error("value", f"Der Zählerstand ist {text} Ablesung ({format_value(other.value)} m³). "
                                        "Bitte prüfen oder unten bestätigen.")
        return data


class PhotoReadingForm(forms.Form):
    pool = forms.BooleanField(label="Pool", required=False)
    cistern = forms.BooleanField(label="Zisterne", required=False)
    watering = forms.BooleanField(label="Gießen", required=False)
    note = forms.CharField(label="Bemerkung", max_length=2000, required=False, widget=forms.Textarea(attrs={"rows": 2}))
    value = forms.DecimalField(
        label="Zählerstand in m³", min_value=0, max_digits=10, decimal_places=3,
        localize=True, widget=forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off"}),
    )


def format_value(value):
    return f"{value.normalize():f}".replace(".", ",")


class PeriodForm(forms.Form):
    von = forms.DateField(label="Von", widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))
    bis = forms.DateField(label="Bis", widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))

    def clean(self):
        data = super().clean()
        if data.get("von") and data.get("bis") and data["von"] > data["bis"]:
            raise forms.ValidationError("Der Beginn liegt nach dem Ende.")
        return data
