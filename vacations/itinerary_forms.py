from django import forms

from .itinerary_models import Itinerary, Stage


class ItineraryForm(forms.ModelForm):
    class Meta:
        model = Itinerary
        fields = [
            "flight", "roundtrip", "goal", "preferences", "start_date", "end_date",
            "arrival_place", "departure_place", "arrival_flight_number", "departure_flight_number",
            "arrival_details", "departure_details",
        ]
        widgets = {
            "flight": forms.Select(choices=[(False, "Nicht-Flugreise"), (True, "Flugreise")]),
            "start_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "end_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "preferences": forms.Textarea(attrs={"rows": 3}),
            "arrival_details": forms.Textarea(attrs={"rows": 2}),
            "departure_details": forms.Textarea(attrs={"rows": 2}),
        }

    def clean(self):
        data = super().clean()
        start, end = data.get("start_date"), data.get("end_date")
        if start and end and end < start:
            self.add_error("end_date", "Das Reiseende darf nicht vor dem Reisebeginn liegen.")
        return data


class StageForm(forms.ModelForm):
    link = forms.URLField(label="Link", assume_scheme="https", max_length=1500, required=False)

    class Meta:
        model = Stage
        fields = [
            "title", "position", "day", "time", "latitude", "longitude",
            "lodging", "check_in", "check_out", "notes", "link",
        ]
        widgets = {
            "day": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "time": forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
            "check_in": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "check_out": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def clean_position(self):
        position = self.cleaned_data["position"]
        return self.instance.position if position is None else position

    def clean(self):
        data = super().clean()
        if data.get("time") is not None and "day" in data and data["day"] is None:
            self.add_error("time", "Gib zur Uhrzeit auch ein Datum an.")
        if "latitude" in data and "longitude" in data:
            if (data["latitude"] is None) != (data["longitude"] is None):
                missing = "latitude" if data["latitude"] is None else "longitude"
                self.add_error(missing, "Gib beide Koordinaten ein oder lass beide leer.")
        check_in, check_out = data.get("check_in"), data.get("check_out")
        if check_in and check_out and check_out <= check_in:
            self.add_error("check_out", "Die Abreise muss nach der Anreise liegen.")
        return data
