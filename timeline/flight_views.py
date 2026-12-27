from datetime import datetime, timezone as datetime_timezone
from xml.etree.ElementTree import Element, SubElement, tostring

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.validators import MaxValueValidator, MinValueValidator, URLValidator
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_safe

from core.branding import APP_NAME
from core.modules import module_active
from vacations.forms import VacationChoiceField
from vacations.models import Vacation

from .flight_geometry import split_samples
from .flight_import import MAX_TRACE_BYTES, import_adsblol, trace_bytes
from .forms import FIRST_MAP_DAY, LAST_MAP_DAY, TimelineDay
from .models import Flight


UTC = datetime_timezone.utc
GPX_NAMESPACE = "http://www.topografix.com/GPX/1/1"
ADS_B_ARCHIVE = "https://www.adsb.lol/docs/open-data/historical"
ODBL_URL = "https://opendatacommons.org/licenses/odbl/1-0/"


class UTCDateTimeField(forms.DateTimeField):
    def to_python(self, value):
        with timezone.override(UTC):
            return super().to_python(value)


def _archive_url(day):
    return f"https://github.com/adsblol/globe_history_{day.year}/releases/tag/v{day:%Y.%m.%d}-planes-readsb-prod-0"


class FlightImportForm(forms.Form):
    trace = forms.FileField(
        label="readsb-Datei (JSON oder gzip)",
        widget=forms.ClearableFileInput(attrs={"accept": ".json,.gz,application/json,application/gzip"}),
    )
    day = forms.DateField(
        label="Tag in der Zeitachse", input_formats=["%Y-%m-%d"],
        validators=[MinValueValidator(FIRST_MAP_DAY), MaxValueValidator(LAST_MAP_DAY)],
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    start = UTCDateTimeField(
        label="Spur ab (UTC)", widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
    )
    end = UTCDateTimeField(
        label="Spur bis (UTC)", widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
    )
    origin = forms.RegexField(
        label="Abflug (IATA)", regex=r"^[A-Za-z]{3}\Z", max_length=3,
        error_messages={"invalid": "Gib einen IATA-Code mit drei Buchstaben ein."},
    )
    destination = forms.RegexField(
        label="Ziel (IATA)", regex=r"^[A-Za-z]{3}\Z", max_length=3,
        error_messages={"invalid": "Gib einen IATA-Code mit drei Buchstaben ein."},
    )
    number = forms.CharField(label="Flugnummer", max_length=16)
    callsign = forms.RegexField(
        label="Rufzeichen aus der Datei", regex=r"^[A-Za-z0-9]{1,8}\Z", max_length=8,
        error_messages={"invalid": "Gib bis zu acht Buchstaben oder Ziffern ein."},
    )
    source_url = forms.URLField(
        label="Abweichender Quellenlink (optional)", required=False, max_length=1000,
        assume_scheme="https", validators=[URLValidator(schemes=["https"])],
        help_text="Sonst wird der Link zum Tagesarchiv für das Startdatum in UTC gespeichert.",
    )

    def clean_trace(self):
        trace = self.cleaned_data["trace"]
        if trace.size > MAX_TRACE_BYTES:
            raise forms.ValidationError("Die JSON-Datei darf höchstens 16 MiB groß sein.")
        return trace

    def clean(self):
        data = super().clean()
        start, end = data.get("start"), data.get("end")
        if start is not None and end is not None and start >= end:
            self.add_error("end", "Das Ende muss nach dem Beginn liegen.")
        return data


class FlightEditForm(forms.Form):
    number = forms.CharField(label="Flugnummer", max_length=16)

    def __init__(self, flight, owner, *args, **kwargs):
        super().__init__(*args, initial={"number": flight.number}, **kwargs)
        if "vacations" in settings.APP_MODULES and module_active(owner, "vacations"):
            self.fields["vacation"] = VacationChoiceField(
                label="Urlaub (optional)", required=False, empty_label="Kein Urlaub zugeordnet",
                initial=flight.vacation_id,
                queryset=Vacation.objects.filter(
                    Q(status=Vacation.Status.CONFIRMED) | Q(pk=flight.vacation_id), source__owner=owner,
                ),
                error_messages={"invalid_choice": "Wähle einen bestätigten Urlaub aus der Liste."},
            )

    def clean_number(self):
        number = self.cleaned_data["number"].upper()
        if len(number) > 16 or not number.isprintable():
            raise forms.ValidationError("Die Flugnummer ist ungültig.")
        return number


def _day_url(day):
    return f"{reverse('timeline:overview')}?tag={day.isoformat()}#flight-archive"


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
@sensitive_post_parameters()
@sensitive_variables()
def flight_import(request):
    chosen_day = TimelineDay(request.GET)
    day = chosen_day.cleaned_data["tag"] if chosen_day.is_valid() else timezone.localdate()
    archive_day = day
    submitted = request.method == "POST"
    form = FlightImportForm(request.POST if submitted else None, request.FILES if submitted else None,
                            initial={"day": day})
    if submitted:
        valid = form.is_valid()
        fields = form.cleaned_data.copy()
        if fields.get("day") is not None:
            day = fields["day"]
        if fields.get("start") is not None:
            archive_day = fields["start"].astimezone(UTC).date()
        if valid:
            trace = fields.pop("trace")
            fields["source_url"] = fields["source_url"] or _archive_url(archive_day)
            try:
                flight, created = import_adsblol(request.user, trace_bytes(trace), **fields)
            except ValueError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, "Flugspur importiert." if created else "Diese Flugspur ist bereits gespeichert.")
                return redirect(_day_url(flight.day))
    return render(request, "timeline/flight_import.html", {
        "form": form, "day_url": _day_url(day), "archive_day": archive_day, "archive_url": _archive_url(archive_day),
    })


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
@sensitive_post_parameters()
@sensitive_variables()
@transaction.atomic
def flight_edit(request, pk):
    submitted = request.method == "POST"
    flights = Flight.objects.defer("samples")
    if submitted:
        flights = flights.select_for_update()
    flight = get_object_or_404(flights, owner=request.user, pk=pk)
    form = FlightEditForm(flight, request.user, request.POST if submitted else None)
    day_url = _day_url(flight.day)
    if submitted and form.is_valid():
        fields = ["number"]
        if "vacation" in form.cleaned_data and "vacation" in request.POST:
            vacation = form.cleaned_data["vacation"]
            if vacation is not None:
                vacation = form.fields["vacation"].queryset.select_for_update(of=("self",)).filter(
                    pk=vacation.pk,
                ).only("pk").first()
            if form.cleaned_data["vacation"] is not None and vacation is None:
                form.add_error("vacation", "Wähle einen bestätigten Urlaub aus der Liste.")
            else:
                flight.vacation = vacation
                fields.append("vacation")
        if not form.errors:
            flight.number = form.cleaned_data["number"]
            flight.save(update_fields=fields)
            messages.success(request, "Flugangaben gespeichert.")
            return redirect(day_url)
    return render(request, "timeline/flight_edit.html", {"flight": flight, "form": form, "day_url": day_url})


@login_required
@require_safe
@never_cache
@sensitive_variables()
def flight_gpx(request, pk):
    flight = get_object_or_404(Flight, owner=request.user, pk=pk)
    root = Element("gpx", {"xmlns": GPX_NAMESPACE, "version": "1.1", "creator": APP_NAME})
    title = f"{flight.number} · {flight.origin} – {flight.destination}"
    metadata = SubElement(root, "metadata")
    SubElement(metadata, "name").text = title
    SubElement(metadata, "desc").text = "Flugzeugpositionen von adsb.lol · ODbL 1.0"
    copyright_info = SubElement(metadata, "copyright", {"author": "adsb.lol"})
    SubElement(copyright_info, "license").text = ODBL_URL
    source = SubElement(metadata, "link", {"href": flight.source_url or ADS_B_ARCHIVE})
    SubElement(source, "text").text = "Quelldaten von adsb.lol"
    track = SubElement(root, "trk")
    SubElement(track, "name").text = title
    for samples in split_samples(flight.samples):
        segment = SubElement(track, "trkseg")
        for timestamp, latitude, longitude, altitude, _speed in samples:
            point = SubElement(segment, "trkpt", {"lat": f"{latitude:.8f}", "lon": f"{longitude:.8f}"})
            if altitude is not None and altitude != "ground":
                SubElement(point, "ele").text = f"{altitude * 0.3048:.3f}"
            SubElement(point, "time").text = datetime.fromtimestamp(timestamp, UTC).isoformat().replace("+00:00", "Z")
    return HttpResponse(tostring(root, encoding="utf-8", xml_declaration=True), content_type="application/gpx+xml",
                        headers={"Content-Disposition": f'attachment; filename="Flug-{flight.pk}.gpx"'})


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def flight_delete(request, pk):
    flight = get_object_or_404(Flight.objects.defer("samples"), owner=request.user, pk=pk)
    day_url = _day_url(flight.day)
    if request.method == "POST":
        flight.delete()
        messages.success(request, "Flugspur gelöscht.")
        return redirect(day_url)
    return render(request, "timeline/flight_delete.html", {"flight": flight, "day_url": day_url})
