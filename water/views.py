from datetime import timedelta
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Exists, F, OuterRef, Q, Subquery
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts.models import Account

from .forms import MeterForm, PeriodForm, PhotoReadingForm, ReadingForm, format_value
from .models import Reading, WaterMeter, WaterPhoto
from .retention import plan
from .reference import previous_label
from .stats import daily_use, default_period

PERIODS = ((30, "30 Tage"), (180, "180 Tage"), (365, "1 Jahr"))


@login_required
@require_safe
def meters(request):
    records = WaterMeter.objects.filter(owner=request.user).defer("photo").annotate(
        reading_count=Count("readings"), has_photo=Q(photo__isnull=False),
        has_captures=Exists(WaterPhoto.objects.filter(meter_id=OuterRef("pk"))),
    ).order_by(F("installed_at").desc(nulls_last=True))
    return render(request, "water/meters.html", {"meters": records, "now": timezone.now()})


def _lock_water_owner(owner):
    # Zählerimport und mobile Aufnahmen verwenden jeweils eine dieser Zeilensperren.
    get_user_model().objects.select_for_update(no_key=True).get(pk=owner.pk)
    Account.objects.select_for_update().get(user_id=owner.pk)


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@transaction.atomic
def meter_edit(request, pk=None):
    records = WaterMeter.objects.filter(owner=request.user).defer("photo")
    if request.method == "POST":
        _lock_water_owner(request.user)
        records = records.select_for_update()
    meter = get_object_or_404(records, pk=pk) if pk is not None else WaterMeter(owner=request.user)
    form = MeterForm(request.POST if request.method == "POST" else None, instance=meter)
    if form.is_valid():
        form.save()
        messages.success(request, "Wasserzähler gespeichert.")
        return redirect("water:meters")
    return render(request, "water/meter_form.html", {"meter": meter, "form": form})


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@transaction.atomic
def meter_delete(request, pk):
    records = WaterMeter.objects.filter(owner=request.user).defer("photo")
    if request.method == "POST":
        _lock_water_owner(request.user)
        records = records.select_for_update()
    meter = get_object_or_404(records, pk=pk)
    if meter.readings.exists() or meter.captures.exists():
        messages.warning(request, "Der Wasserzähler ist mit Ablesungen oder Fotos verknüpft.")
        return redirect("water:meters")
    if request.method == "POST":
        meter.delete()
        messages.success(request, "Wasserzähler gelöscht.")
        return redirect("water:meters")
    return render(request, "water/meter_delete.html", {"meter": meter})


@login_required
@require_safe
def photo(request, pk):
    record = get_object_or_404(WaterMeter, owner=request.user, pk=pk)
    if not record.photo:
        raise Http404
    return HttpResponse(bytes(record.photo), content_type="image/jpeg",
                        headers={"Cache-Control": "private, no-store"})


@login_required
@never_cache
@require_safe
def photo_archive(request):
    photos = WaterPhoto.objects.filter(owner=request.user).defer("image").select_related(
        "meter", "reading",
    ).defer("meter__photo").order_by("-measured_at", "-pk")
    pinned_only = request.GET.get("belege") == "1"
    if pinned_only:
        photos = photos.filter(pinned=True)
    page = Paginator(photos, 20).get_page(request.GET.get("seite"))
    if page.object_list:
        reasons = plan(request.user.pk, timezone.localdate())
        for photo in page:
            photo.reason = reasons.get(photo.pk)
    return render(request, "water/photo_archive.html", {"page": page, "pinned_only": pinned_only})


@login_required
@never_cache
@require_POST
def pin_reading_photo(request, pk):
    value = request.POST.get("pinned")
    if value not in ("0", "1"):
        return HttpResponseBadRequest("Bitte die Aufbewahrung erneut auswählen.")
    pinned = value == "1"
    if not WaterPhoto.objects.filter(owner=request.user, pk=pk).update(pinned=pinned):
        raise Http404
    messages.success(request, "Beweisfoto dauerhaft geschützt." if pinned else "Schutz aufgehoben.")
    return redirect("water:reading_photo", pk=pk)


@login_required
@never_cache
@require_safe
def reading_photo_image(request, pk):
    photo = get_object_or_404(WaterPhoto.objects.only("image"), owner=request.user, pk=pk)
    return HttpResponse(bytes(photo.image), content_type="image/jpeg",
                        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def reading_photo(request, pk):
    photo = get_object_or_404(
        WaterPhoto.objects.defer("image", "meter__photo").select_related("meter", "reading"),
        owner=request.user, pk=pk,
    )
    form = PhotoReadingForm(
        request.POST if request.method == "POST" else None,
        initial={"value": photo.detected_value},
    )
    if request.method == "POST" and photo.reading_id:
        return redirect("water:edit", pk=photo.reading_id)
    if form.is_valid():
        from .mobile import store_photo_reading

        try:
            extras = {key: form.cleaned_data[key] for key in ("pool", "cistern", "watering", "note")}
            store_photo_reading(photo, form.cleaned_data["value"], extras=extras)
        except ValidationError as error:
            errors = {
                "invalid_value": "Bitte den Zählerstand prüfen.",
                "invalid_ticket": "Der Wasserzähler für diesen Aufnahmezeitpunkt ist nicht verfügbar.",
                "value_conflict": "Der Wert passt nicht zu den benachbarten Ablesungen. Bitte prüfe ihn erneut.",
                "reading_conflict": "Für diesen Zeitpunkt gibt es bereits eine Ablesung. Öffne sie im Wasserverbrauch.",
            }
            form.add_error("value", errors.get(error.code, "Die Ablesung konnte nicht gespeichert werden."))
        else:
            messages.success(request, "Ablesung gespeichert.")
            return redirect("water:reading_photo", pk=photo.pk)
    return render(request, "water/reading_photo.html", {
        "photo": photo, "form": form,
        "previous": previous_label(request.user.pk, photo.meter, photo.measured_at),
    })


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@transaction.atomic
def delete_reading_photo(request, pk):
    photos = WaterPhoto.objects.defer("image")
    if request.method == "POST":
        photos = photos.select_for_update()
    photo = get_object_or_404(photos, owner=request.user, pk=pk)
    if photo.pinned:
        messages.warning(request, "Hebe zuerst den Schutz des Beweisfotos auf.")
        return redirect("water:reading_photo", pk=pk)
    if request.method == "POST":
        photo.delete()
        messages.success(request, "Foto gelöscht.")
        return redirect("water:photo_archive")
    return render(request, "water/delete_reading_photo.html", {"photo": photo})


def _chart_data(days, use, readings, start, end):
    local_times = [timezone.localtime(reading.measured_at) for reading in readings]
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "days": [
            {
                "date": day.isoformat(),
                "litres": round(float(use[day].litres), 1) if day in use else None,
                "averaged": day in use and use[day].averaged,
            }
            for day in days
        ],
        # Die Uhrzeit steht als Tagesbruchteil, damit das Diagramm keine Zeitzone kennen muss.
        "readings": [
            {
                "date": local.date().isoformat(),
                "fraction": round((local.hour * 60 + local.minute) / 1440, 4),
                "value": float(reading.value),
                "extras": reading.extras,
                "meter": reading.meter_id,
            }
            for local, reading in zip(local_times, readings)
        ],
    }


@login_required
@require_safe
def overview(request):
    readings = Reading.objects.filter(owner=request.user)
    ordered = list(readings.order_by("measured_at"))
    points = [(reading.measured_at, reading.value, reading.meter_id) for reading in ordered]
    if not points:
        return render(request, "water/overview.html", {"empty": True})
    first_day, last_day = timezone.localdate(points[0][0]), timezone.localdate(points[-1][0])
    start, end = default_period(last_day)
    form = PeriodForm(request.GET if "von" in request.GET or "bis" in request.GET else None,
                      initial={"von": start, "bis": end})
    if form.is_valid():
        # Außerhalb der Ablesungen gibt es nichts zu zeigen; begrenzt zugleich die Tagesliste.
        start = min(max(form.cleaned_data["von"], first_day), last_day)
        end = max(min(form.cleaned_data["bis"], last_day), start)
    else:
        start = max(start, first_day)

    use = daily_use(points)
    days = [start + timedelta(days=offset) for offset in range((end - start).days + 1)]
    shown = [reading for reading in ordered if start <= timezone.localdate(reading.measured_at) <= end]
    known = [(day, use[day].litres) for day in days if day in use]
    total = sum(litres for _, litres in known)
    photo_id = WaterPhoto.objects.filter(owner=request.user, reading_id=OuterRef("pk")).values("pk")
    rows = readings.select_related("meter").defer("meter__photo").annotate(photo_id=Subquery(photo_id[:1]))
    page = Paginator(rows, 30).get_page(request.GET.get("seite"))
    _add_changes(page.object_list, readings)
    selection = {"von": start.isoformat(), "bis": end.isoformat()}
    presets = [(label, max(first_day, last_day - timedelta(days=length - 1))) for length, label in PERIODS]
    presets.append(("Alles", first_day))
    # Kurze Reihen ergeben mehrfach denselben Zeitraum. Dann genügt der erste Eintrag.
    unique = {since: label for label, since in reversed(presets)}
    return render(request, "water/overview.html", {
        "form": form,
        "start": start,
        "end": end,
        "presets": [
            (label, "?" + urlencode({"von": since.isoformat(), "bis": last_day.isoformat()}),
             (since, last_day) == (start, end))
            for since, label in reversed(unique.items())
        ],
        "latest": page.paginator.object_list.first(),
        "known_days": len(known),
        "average": total / len(known) if known else None,
        "total": total / 1000,
        "peak": max(known, key=lambda item: item[1]) if known else None,
        "chart": _chart_data(days, use, shown, start, end),
        "page": page,
        "selection": urlencode(selection),
    })


def _add_changes(rows, readings):
    """Ergänzt je Zeile die Differenz zur vorigen Ablesung in Litern."""
    rows = list(rows)
    if not rows:
        return
    before = readings.filter(measured_at__lt=rows[-1].measured_at).first()
    for row, previous in zip(rows, [*rows[1:], before]):
        row.previous = previous
        row.changed_meter = previous is not None and row.meter_id != previous.meter_id
        row.litres = (row.value - previous.value) * 1000 if previous and not row.changed_meter else None


def _form_page(request, reading, title, success):
    form = ReadingForm(request.POST if request.method == "POST" else None, instance=reading)
    if form.is_valid():
        form.save()
        messages.success(request, success)
        return redirect("water:overview")
    photo = (WaterPhoto.objects.filter(owner=request.user, reading=reading).only("pk").first()
             if reading.pk else None)
    meter = WaterMeter.for_time(request.user.pk, reading.measured_at)
    return render(request, "water/form.html", {
        "form": form, "title": title, "reading": reading, "photo": photo,
        "previous": previous_label(request.user.pk, meter, reading.measured_at),
    })


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@transaction.atomic
def create(request):
    if request.method == "POST":
        _lock_water_owner(request.user)
    now = timezone.now().replace(second=0, microsecond=0)
    return _form_page(request, Reading(owner=request.user, measured_at=now), "Ablesung erfassen", "Ablesung gespeichert.")


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@transaction.atomic
def edit(request, pk):
    if request.method == "POST":
        _lock_water_owner(request.user)
    reading = get_object_or_404(Reading, owner=request.user, pk=pk)
    return _form_page(request, reading, "Ablesung bearbeiten", "Ablesung geändert.")


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
def delete(request, pk):
    reading = get_object_or_404(Reading, owner=request.user, pk=pk)
    if request.method == "POST":
        reading.delete()
        messages.success(request, "Ablesung gelöscht.")
        return redirect("water:overview")
    return render(request, "water/delete.html", {"reading": reading})


def dashboard_cards(request):
    def latest_card():
        latest = Reading.objects.filter(owner=request.user).first()
        return {
            "title": "Wasserzähler",
            "value": f"{format_value(latest.value)} m³" if latest else "Noch keine Ablesung",
            "detail": f"Abgelesen am {date_format(timezone.localtime(latest.measured_at), 'd.m.Y')}" if latest else "",
            "url": reverse("water:overview"),
            "symbol": "m³",
        }

    yield {
        "key": "water.create",
        "type": "action",
        "title": "Wasserzähler ablesen",
        "description": "Neuen Zählerstand erfassen.",
        "url": reverse("water:create"),
        "art": "water",
    }
    yield {
        "key": "water.latest",
        "type": "card",
        "title": "Letzten Wasserzählerstand auf der Startseite anzeigen",
        "load": latest_card,
    }
