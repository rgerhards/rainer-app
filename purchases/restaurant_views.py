from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import F
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from .models import Restaurant
from .services import _lock_owner


class RestaurantForm(forms.ModelForm):
    class Meta:
        model = Restaurant
        fields = ["name", "address"]
        labels = {"name": "Name", "address": "Adresse (optional)"}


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
    visits = []
    if restaurant.pk is not None:
        visits = restaurant.receipts.filter(owner=request.user).only(
            "purchase_date", "receipt_time", "receipt_number", "rating", "rating_comment",
        ).order_by(F("purchase_date").desc(nulls_last=True), F("receipt_time").desc(nulls_last=True), "-pk")
    return render(request, "purchases/restaurants_form.html", {
        "restaurant": restaurant, "form": form, "visits": visits,
    })


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def restaurant_delete(request, pk):
    restaurant = get_object_or_404(Restaurant, owner=request.user, pk=pk)
    if request.method == "POST":
        with transaction.atomic():
            _lock_owner(request.user.pk)
            restaurant.delete()
        messages.success(request, "Restaurant gelöscht.")
        return redirect("purchases:restaurants")
    return render(request, "purchases/restaurants_delete.html", {"restaurant": restaurant})
