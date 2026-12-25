from django import forms

from vacations.forms import VacationChoiceField
from vacations.models import Vacation


class TrackVacationForm(forms.Form):
    vacation = VacationChoiceField(
        label="Reise", empty_label="Reise auswählen", queryset=Vacation.objects.none(),
    )

    def __init__(self, *args, vacations, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["vacation"].queryset = vacations
