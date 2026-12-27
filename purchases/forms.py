from django import forms
from core.modules import module_active
from django.db.models import Q
from django.utils.html import format_html

from vacations.forms import VacationChoiceField
from vacations.models import Vacation

from .models import Restaurant


class ReceiptNotesForm(forms.Form):
    comment = forms.CharField(
        label="Kommentar zum Kassenbon (optional)", required=False, max_length=5000,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    is_warranty = forms.BooleanField(label="Garantiebeleg", required=False)

    def __init__(self, receipt, *args, **kwargs):
        super().__init__(*args, initial={"comment": receipt.comment, "is_warranty": receipt.is_warranty}, **kwargs)
        if module_active(receipt.owner, "vacations"):
            self.fields["vacation"] = VacationChoiceField(
                label="Urlaub (optional)", required=False, empty_label="Kein Urlaub zugeordnet",
                initial=receipt.vacation_id,
                queryset=Vacation.objects.filter(source__owner=receipt.owner_id).filter(
                    Q(status__in=[Vacation.Status.CONFIRMED, Vacation.Status.PENDING]) | Q(pk=receipt.vacation_id),
                ),
                error_messages={"invalid_choice": "Wähle einen Urlaub aus der Liste."},
            )


class RatingForm(forms.Form):
    rating = forms.TypedChoiceField(
        label="Sterne", required=False, coerce=int, empty_value=None,
        choices=[
            ("", "Ohne Sterne"),
            *(
                (value, format_html(
                    '<span class="rating-star" aria-hidden="true"></span><span class="visually-hidden">{}</span>',
                    "1 Stern" if value == 1 else f"{value} Sterne",
                ))
                for value in range(1, 6)
            ),
        ],
        widget=forms.RadioSelect(attrs={"class": "rating-options"}),
        error_messages={"invalid_choice": "Wähle einen bis fünf Sterne oder „Ohne Sterne“."},
    )
    rating_comment = forms.CharField(
        label="Kommentar zur Bewertung (optional)", required=False, empty_value=None, max_length=5000,
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def __init__(self, target, *args, initial=None, **kwargs):
        super().__init__(*args, initial={
            "rating": target.rating if target.rating is not None else "",
            "rating_comment": target.rating_comment,
            **(initial or {}),
        }, **kwargs)


class ReceiptRatingForm(RatingForm):
    restaurant = forms.ModelChoiceField(
        label="Restaurant (optional)", required=False, queryset=Restaurant.objects.none(),
        empty_label="Kein Restaurant zugeordnet",
        error_messages={"invalid_choice": "Wähle ein Restaurant aus der Liste."},
    )

    def __init__(self, receipt, *args, **kwargs):
        super().__init__(
            receipt, *args, prefix="receipt-rating", initial={"restaurant": receipt.restaurant_id}, **kwargs,
        )
        self.fields["restaurant"].queryset = Restaurant.objects.filter(owner_id=receipt.owner_id)


class DishRatingForm(RatingForm):
    is_main_dish = forms.BooleanField(
        label="Als Hauptgericht markieren", required=False,
        help_text="Entfernst du die Markierung, werden Sterne und Kommentar für dieses Gericht gelöscht.",
    )

    def __init__(self, line, *args, **kwargs):
        super().__init__(line, *args, prefix="dish-rating", initial={"is_main_dish": line.is_main_dish}, **kwargs)

    def clean(self):
        cleaned = super().clean()
        if (
            not self.initial["is_main_dish"] and not cleaned.get("is_main_dish")
            and (cleaned.get("rating") is not None or cleaned.get("rating_comment"))
        ):
            self.add_error("is_main_dish", "Markiere die Position als Hauptgericht, um sie zu bewerten.")
        return cleaned
