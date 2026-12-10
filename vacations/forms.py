from django import forms

from core.images import ACCEPT, normalize_photo

from .models import Vacation, VacationStop


class VacationReviewForm(forms.ModelForm):
    year = forms.IntegerField(label="Jahr", min_value=1, max_value=9999, required=False)
    notes = forms.CharField(label="Eigene Notizen", required=False, max_length=50_000, widget=forms.Textarea)

    class Meta:
        model = Vacation
        fields = ["destination", "year", "start_date", "end_date", "period", "notes", "status"]
        labels = {
            "destination": "Reiseziel oder Titel",
            "start_date": "Beginn",
            "end_date": "Ende",
            "period": "Zeitraum in Worten",
            "status": "Status",
        }
        widgets = {
            "start_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "end_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
        }

    def clean(self):
        data = super().clean()
        start = data.get("start_date")
        end = data.get("end_date")
        year = data.get("year")
        if start:
            if year is None:
                data["year"] = start.year
            elif year != start.year:
                self.add_error("year", "Das Jahr muss dem Beginn der Reise entsprechen.")
        if end and (not start or end < start):
            self.add_error("end_date", "Das Ende setzt einen Beginn voraus und darf nicht davor liegen.")
        if data.get("status") == Vacation.Status.CONFIRMED and not data.get("destination"):
            self.add_error("destination", "Gib einen Titel für die bestätigte Reise an.")
        return data


class VacationPhotoForm(forms.Form):
    photo = forms.FileField(
        label="Bilddatei",
        widget=forms.ClearableFileInput(attrs={"accept": ACCEPT}),
    )

    def clean_photo(self):
        return normalize_photo(self.cleaned_data["photo"])


class VacationStopForm(forms.ModelForm):
    latitude = forms.DecimalField(label="Breitengrad", min_value=-90, max_value=90, decimal_places=6)
    longitude = forms.DecimalField(label="Längengrad", min_value=-180, max_value=180, decimal_places=6)

    class Meta:
        model = VacationStop
        fields = ["name", "latitude", "longitude"]
        labels = {"name": "Ortsname"}
