from django import forms
from django.utils.formats import date_format

from vacations.models import Vacation


class VacationChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, vacation):
        title = vacation.destination or "Reise ohne Titel"
        period = vacation.period or vacation.year or "Ohne Datum"
        if vacation.start_date:
            period = date_format(vacation.start_date, "d.m.Y")
            if vacation.end_date and vacation.end_date != vacation.start_date:
                period = f"{period}–{date_format(vacation.end_date, 'd.m.Y')}"
        return f"{title} · {period} · {vacation.get_status_display()}"


class TrackVacationForm(forms.Form):
    vacation = VacationChoiceField(
        label="Reise", empty_label="Reise auswählen", queryset=Vacation.objects.none(),
    )

    def __init__(self, *args, vacations, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["vacation"].queryset = vacations
