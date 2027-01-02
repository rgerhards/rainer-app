from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.views.decorators.http import require_http_methods, require_safe

from accounts.models import Account

from .daily import weekly_chart
from .forms import MeasurementForm
from .models import Measurement
from .sync import status


@login_required
@require_safe
def overview(request):
    page = Paginator(Measurement.objects.visible(request.user), 30).get_page(request.GET.get("seite"))
    return render(request, "rain/overview.html", {
        "page": page, "sync": status(request.user),
        "chart": weekly_chart(request.user) if page.number == 1 and page.paginator.count else None,
    })


def _lock_for_write(request):
    # Verhindert doppelte Messungen beim zweifachen Absenden und das Wiederanlegen gelöschter.
    if request.method == "POST":
        Account.objects.select_for_update().get(user_id=request.user.pk)


def _get(request, pk):
    rows = Measurement.objects.visible(request.user)
    if request.method == "POST":
        # Der Abgleich schreibt ohne Kontosperre in dieselbe Zeile.
        rows = rows.select_for_update()
    return get_object_or_404(rows, pk=pk)


def _form_page(request, measurement, title, success):
    form = MeasurementForm(request.POST if request.method == "POST" else None, instance=measurement)
    if form.is_valid():
        if measurement.pk and form.has_changed():
            measurement.next_version()
        form.save()
        messages.success(request, success)
        return redirect("rain:overview")
    latest = None if measurement.pk else Measurement.objects.visible(request.user).first()
    return render(request, "rain/form.html", {
        "form": form, "title": title, "measurement": measurement, "latest": latest,
    })


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@transaction.atomic
def create(request):
    _lock_for_write(request)
    now = timezone.now().replace(second=0, microsecond=0)
    return _form_page(request, Measurement(owner=request.user, measured_at=now), "Regen erfassen", "Messung gespeichert.")


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@transaction.atomic
def edit(request, pk):
    _lock_for_write(request)
    measurement = _get(request, pk)
    return _form_page(request, measurement, "Messung bearbeiten", "Messung geändert.")


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@transaction.atomic
def delete(request, pk):
    _lock_for_write(request)
    measurement = _get(request, pk)
    if request.method == "POST":
        measurement.remove()
        messages.success(request, "Messung gelöscht.")
        return redirect("rain:overview")
    return render(request, "rain/delete.html", {"measurement": measurement})


def dashboard_cards(request):
    def latest_card():
        latest = Measurement.objects.visible(request.user).first()
        return {
            "title": "Regen",
            "value": f"{latest.amount_text} mm" if latest else "Noch keine Messung",
            "detail": f"Gemessen am {date_format(timezone.localtime(latest.measured_at), 'd.m.Y')}" if latest else "",
            "url": reverse("rain:overview"),
            "symbol": "mm",
        }

    yield {
        "key": "rain.create",
        "type": "action",
        "title": "Regen erfassen",
        "description": "Gemessene Regenmenge eintragen.",
        "url": reverse("rain:create"),
        "art": "rain",
    }
    yield {
        "key": "rain.latest",
        "type": "card",
        "title": "Letzte Regenmessung auf der Startseite anzeigen",
        "load": latest_card,
    }
