from django import forms
from django.conf import settings
from django.db.models import Q

from vacations.forms import VacationChoiceField
from vacations.models import Vacation


class ReceiptNotesForm(forms.Form):
    comment = forms.CharField(
        label="Kommentar zum Kassenbon (optional)", required=False, max_length=5000,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    is_warranty = forms.BooleanField(label="Garantiebeleg", required=False)

    def __init__(self, receipt, *args, **kwargs):
        super().__init__(*args, initial={"comment": receipt.comment, "is_warranty": receipt.is_warranty}, **kwargs)
        if "vacations" in settings.APP_MODULES:
            self.fields["vacation"] = VacationChoiceField(
                label="Urlaub (optional)", required=False, empty_label="Kein Urlaub zugeordnet",
                initial=receipt.vacation_id,
                queryset=Vacation.objects.filter(source__owner=receipt.owner_id).filter(
                    Q(status__in=[Vacation.Status.CONFIRMED, Vacation.Status.PENDING]) | Q(pk=receipt.vacation_id),
                ),
                error_messages={"invalid_choice": "Wähle einen Urlaub aus der Liste."},
            )
