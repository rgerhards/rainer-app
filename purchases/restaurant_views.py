from django import forms
from core.modules import module_active
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from vacations.forms import VacationChoiceField
from vacations.models import Vacation

from .forms import RatingForm
from .models import Restaurant, RestaurantVisit
from .services import _lock_owner


class RestaurantForm(forms.ModelForm):
    class Meta:
        model = Restaurant
        fields = ["name", "address"]
        labels = {"name": "Name", "address": "Adresse (optional)"}


class RestaurantVisitForm(RatingForm):
    day = forms.DateField(label="Datum", widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))
    start_time = forms.TimeField(
        label="Beginn (optional)", required=False,
        widget=forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
    )
    end_time = forms.TimeField(
        label="Ende (optional)", required=False,
        widget=forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
    )
    note = forms.CharField(
        label="Notiz zum Besuch (optional)", required=False, max_length=5000,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    field_order = ["day", "start_time", "end_time", "vacation", "note", "rating", "rating_comment"]

    def __init__(self, visit, *args, **kwargs):
        super().__init__(visit, *args, initial={
            "day": visit.day or timezone.localdate(),
            "start_time": visit.start_time,
            "end_time": visit.end_time,
            "note": visit.note,
        }, **kwargs)
        if module_active(visit.restaurant.owner, "vacations"):
            self.fields["vacation"] = VacationChoiceField(
                label="Urlaub (optional)", required=False, empty_label="Kein Urlaub zugeordnet",
                initial=visit.vacation_id,
                queryset=Vacation.objects.filter(source__owner=visit.restaurant.owner_id).filter(
                    Q(status__in=[Vacation.Status.CONFIRMED, Vacation.Status.PENDING]) | Q(pk=visit.vacation_id),
                ),
                error_messages={"invalid_choice": "Wähle einen Urlaub aus der Liste."},
            )
            self.order_fields(self.field_order)

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("start_time"), cleaned.get("end_time")
        if start is not None and end is not None and end <= start:
            self.add_error("end_time", "Das Ende muss nach dem Beginn liegen.")
        return cleaned


@login_required
@require_safe
@never_cache
def restaurants(request):
    restaurants = Restaurant.objects.filter(owner=request.user)
    return render(request, "purchases/restaurants.html", {"restaurants": restaurants})


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def restaurant_create(request):
    return _restaurant_form(request, Restaurant(owner=request.user))


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def restaurant_edit(request, pk):
    return _restaurant_form(request, get_object_or_404(Restaurant, owner=request.user, pk=pk))


def _restaurant_form(request, restaurant):
    form = RestaurantForm(request.POST if request.method == "POST" else None, instance=restaurant)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                form.save()
        except IntegrityError:
            duplicate = Restaurant.objects.filter(
                owner=request.user, name=restaurant.name, address=restaurant.address,
            ).exclude(pk=restaurant.pk)
            if not duplicate.exists():
                raise
            form.add_error(None, "Ein Restaurant mit diesem Namen und dieser Adresse ist bereits gespeichert.")
        else:
            messages.success(request, "Restaurant gespeichert.")
            return redirect("purchases:restaurant_edit", pk=restaurant.pk)
    visits, manual_visits = [], []
    vacations_enabled = module_active(request.user, "vacations")
    if restaurant.pk is not None:
        visits = restaurant.receipts.filter(owner=request.user).only(
            "purchase_date", "receipt_time", "receipt_number", "rating", "rating_comment",
        ).order_by(F("purchase_date").desc(nulls_last=True), F("receipt_time").desc(nulls_last=True), "-pk")
        manual_visits = restaurant.visits.order_by("-day", F("start_time").desc(nulls_last=True), "-pk")
        if vacations_enabled:
            manual_visits = manual_visits.select_related("vacation__source").only(
                "day", "start_time", "end_time", "note", "rating", "rating_comment",
                "vacation__destination", "vacation__source__owner",
            )
    return render(request, "purchases/restaurants_form.html", {
        "restaurant": restaurant, "form": form, "visits": visits, "manual_visits": manual_visits,
        "vacations_enabled": vacations_enabled,
    })


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def restaurant_delete(request, pk):
    if request.method == "POST":
        with transaction.atomic():
            _lock_owner(request.user.pk)
            restaurant = get_object_or_404(Restaurant.objects.select_for_update(), owner=request.user, pk=pk)
            if restaurant.visits.exists():
                messages.error(request, "Dieses Restaurant hat Besuche ohne Kassenbon und kann deshalb nicht gelöscht werden.")
                return _visit_history(pk)
            restaurant.delete()
        messages.success(request, "Restaurant gelöscht.")
        return redirect("purchases:restaurants")
    restaurant = get_object_or_404(Restaurant, owner=request.user, pk=pk)
    return render(request, "purchases/restaurants_delete.html", {
        "restaurant": restaurant, "has_visits": restaurant.visits.exists(),
    })


def _visit_history(restaurant_pk, visit_pk=None):
    url = reverse("purchases:restaurant_edit", args=[restaurant_pk])
    return redirect(f"{url}#visit-{visit_pk}" if visit_pk else f"{url}#restaurant-visits-without-receipt")


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def restaurant_visit(request, pk, visit_pk=None):
    if request.method == "POST":
        with transaction.atomic():
            _lock_owner(request.user.pk)
            return _visit_form(request, pk, visit_pk)
    return _visit_form(request, pk, visit_pk)


def _visit_form(request, pk, visit_pk):
    restaurant = get_object_or_404(Restaurant, owner=request.user, pk=pk)
    visit = (
        get_object_or_404(restaurant.visits, pk=visit_pk)
        if visit_pk is not None else RestaurantVisit(restaurant=restaurant)
    )
    form = RestaurantVisitForm(visit, request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        for field, value in form.cleaned_data.items():
            setattr(visit, field, value)
        visit.save()
        messages.success(request, "Restaurantbesuch gespeichert.")
        return _visit_history(restaurant.pk, visit.pk)
    return render(request, "purchases/restaurants_visit_form.html", {
        "restaurant": restaurant, "visit": visit, "form": form,
    })


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def restaurant_visit_delete(request, pk, visit_pk):
    visits = RestaurantVisit.objects.filter(restaurant__owner=request.user, restaurant_id=pk).select_related("restaurant")
    if request.method == "POST":
        with transaction.atomic():
            _lock_owner(request.user.pk)
            get_object_or_404(visits, pk=visit_pk).delete()
        messages.success(request, "Restaurantbesuch gelöscht.")
        return _visit_history(pk)
    return render(request, "purchases/restaurants_visit_delete.html", {"visit": get_object_or_404(visits, pk=visit_pk)})
