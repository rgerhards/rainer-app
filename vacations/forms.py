from django import forms
from django.utils.formats import date_format

from core.images import ACCEPT, normalize_photo

from .models import Vacation, VacationComment, VacationShare, VacationSharedText, VacationStop


class VacationChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, vacation):
        title = vacation.destination or "Reise ohne Titel"
        period = vacation.period or vacation.year or "Ohne Datum"
        if vacation.start_date:
            period = date_format(vacation.start_date, "d.m.Y")
            if vacation.end_date and vacation.end_date != vacation.start_date:
                period = f"{period}–{date_format(vacation.end_date, 'd.m.Y')}"
        return f"{title} · {period} · {vacation.get_status_display()}"


class VacationCommentForm(forms.Form):
    day = forms.DateField(
        label="Reisetag (optional)", required=False,
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )
    text = forms.CharField(label="Kommentar", max_length=5000, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, vacation, *args, max_length=5000, **kwargs):
        super().__init__(*args, **kwargs)
        self.vacation = vacation
        if max_length != 5000:
            self.fields["text"] = forms.CharField(
                label="Text", max_length=max_length, widget=forms.Textarea(attrs={"rows": 5}),
            )
        attrs = self.fields["day"].widget.attrs
        if vacation and vacation.start_date:
            attrs["min"] = vacation.start_date.isoformat()
        if vacation and vacation.end_date:
            attrs["max"] = vacation.end_date.isoformat()

    def clean_day(self):
        day = self.cleaned_data["day"]
        if day and self.vacation and (
            (self.vacation.start_date and day < self.vacation.start_date)
            or (self.vacation.end_date and day > self.vacation.end_date)
        ):
            raise forms.ValidationError("Bitte wähle einen Tag innerhalb der Reise.")
        return day


class VacationReviewForm(forms.ModelForm):
    year = forms.IntegerField(label="Jahr", min_value=1, max_value=9999, required=False)
    version = forms.IntegerField(required=False, widget=forms.HiddenInput, min_value=1)

    class Meta:
        model = Vacation
        fields = ["destination", "hotel", "year", "start_date", "end_date", "period", "status", "version"]
        labels = {
            "destination": "Reiseziel oder Titel",
            "hotel": "Hotel oder Unterkunft (optional)",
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
        if start and "year" in self.fields:
            if year is None:
                data["year"] = start.year
            elif year != start.year:
                self.add_error("year", "Das Jahr muss dem Beginn der Reise entsprechen.")
        if end and (not start or end < start):
            self.add_error("end_date", "Das Ende setzt einen Beginn voraus und darf nicht davor liegen.")
        if data.get("status") == Vacation.Status.CONFIRMED and not data.get("destination"):
            self.add_error("destination", "Gib einen Titel für die bestätigte Reise an.")
        return data


class VacationCreateForm(VacationReviewForm):
    year = None
    version = None
    notes = forms.CharField(label="Private Anmerkung", required=False, max_length=50_000, widget=forms.Textarea)
    destination = forms.CharField(label="Reiseziel oder Titel", max_length=250)
    start_date = forms.DateField(
        label="Beginn (optional)", required=False,
        widget=VacationReviewForm.Meta.widgets["start_date"],
    )
    latitude = forms.DecimalField(label="Breitengrad", min_value=-90, max_value=90, decimal_places=6, required=False)
    longitude = forms.DecimalField(label="Längengrad", min_value=-180, max_value=180, decimal_places=6, required=False)

    class Meta(VacationReviewForm.Meta):
        fields = ["destination", "start_date", "end_date", "hotel", "notes", "latitude", "longitude"]
        labels = {**VacationReviewForm.Meta.labels, "end_date": "Ende (optional)"}

    def clean(self):
        data = super().clean()
        if "latitude" in data and "longitude" in data:
            if (data["latitude"] is None) != (data["longitude"] is None):
                missing = "latitude" if data["latitude"] is None else "longitude"
                self.add_error(missing, "Gib beide Koordinaten ein oder lass beide leer.")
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


class SharedStopForm(VacationStopForm):
    version = forms.IntegerField(widget=forms.HiddenInput, min_value=1)

    class Meta(VacationStopForm.Meta):
        fields = [*VacationStopForm.Meta.fields, "version"]


class TripTitleForm(forms.Form):
    destination = forms.CharField(label="Reiseziel oder Titel", max_length=250)
    version = forms.IntegerField(widget=forms.HiddenInput, min_value=1)


class TripDatesForm(forms.Form):
    start_date = forms.DateField(
        label="Beginn", required=False, widget=VacationReviewForm.Meta.widgets["start_date"],
    )
    end_date = forms.DateField(label="Ende", required=False, widget=VacationReviewForm.Meta.widgets["end_date"])
    version = forms.IntegerField(widget=forms.HiddenInput, min_value=1)

    def clean(self):
        data = super().clean()
        start, end = data.get("start_date"), data.get("end_date")
        if end and (not start or end < start):
            self.add_error("end_date", "Das Ende setzt einen Beginn voraus und darf nicht davor liegen.")
        return data


class TripShareForm(forms.Form):
    username = forms.CharField(label="Kontoname", max_length=150)
    role = forms.ChoiceField(label="Recht", choices=VacationShare.Role.choices, initial=VacationShare.Role.READ)


class PersonalEntryForm(VacationCommentForm):
    kind = forms.ChoiceField(label="Art", choices=VacationComment.Kind.choices, initial=VacationComment.Kind.JOURNAL)
    version = forms.IntegerField(widget=forms.HiddenInput, min_value=1)

    def __init__(self, vacation, *args, members=None, **kwargs):
        super().__init__(vacation, *args, max_length=50_000, **kwargs)
        if members is not None:
            from .sharing import person_name

            self.fields["recipients"] = forms.MultipleChoiceField(
                label="Für diese Personen freigeben", required=False, widget=forms.CheckboxSelectMultiple,
                choices=[(str(person.pk), person_name(person)) for person in members],
            )

    def clean(self):
        data = super().clean()
        if data.get("kind") != VacationComment.Kind.NOTE and len(data.get("text", "")) > 5000:
            self.add_error("text", "Dieser Eintrag darf höchstens 5.000 Zeichen enthalten.")
        return data


class SharedEntryForm(VacationCommentForm):
    version = forms.IntegerField(widget=forms.HiddenInput, min_value=1)

    def __init__(self, vacation, kind, *args, stop=None, target_day=None, **kwargs):
        super().__init__(vacation, *args, **kwargs)
        self.fields["text"].label = "Text"
        if kind == VacationSharedText.Kind.COMMENT or stop or target_day:
            self.fields.pop("day")
        elif kind == VacationSharedText.Kind.LABEL:
            self.fields["day"].required = True
            self.fields["day"].label = "Reisetag"
