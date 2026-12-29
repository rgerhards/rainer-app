from uuid import uuid4

from django.apps import apps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_safe

from .wifi_forms import AreaForm, NewPlaceForm, PlaceForm, RevisionForm


AREA_FIELDS = ("area", "lat", "lon", "radius")
CONFLICT_MESSAGE = "Die bekannten Orte wurden inzwischen geändert. Öffne den aktuellen Stand und wiederhole deine Änderung."


def _read(request):
    if not apps.is_installed("lunch"):
        raise Http404
    from lunch.wifi_places import read_places

    return read_places(request.account)


def _display_ssid(raw):
    if len(raw) >= 2 and raw.startswith('"') and raw.endswith('"'):
        return raw[1:-1]
    return raw


def _raw_ssids(place):
    return place.get("ssids", [place["ssid"]])


def _place_summary(group):
    place = group[0]
    single_location = len(group) == 1 and not place["area"]
    areas = [
        {
            **row,
            "title": (
                f"Standort von {place['name']}" if single_location else row["area"] or f"Bereich {index}"
            ),
        }
        for index, row in enumerate(group, start=1)
    ]
    return {
        **place,
        "wlan_names": [_display_ssid(raw) for raw in _raw_ssids(place)],
        "single_location": single_location,
        "areas": areas,
    }


def _find_place(rows, poi):
    group = [row for row in rows if row["poi"] == str(poi)]
    if not group:
        raise Http404
    return group


def _find_area(group, area_id):
    for row in group:
        if row["id"] == str(area_id):
            return row
    raise Http404


@sensitive_variables()
def _save(request, form, rows, message):
    from lunch.mobile import lock_active_account
    from lunch.wifi_places import MAX_PLACES, replace_places

    if len(rows) > MAX_PLACES:
        form.add_error(None, f"Insgesamt sind bis zu {MAX_PLACES} Bereiche möglich.")
        return None
    try:
        with transaction.atomic():
            account = lock_active_account(request.account.pk)
            if account is None or account.epoch != request.account.epoch:
                raise PermissionDenied
            _, _, conflict = replace_places(account, form.cleaned_data["revision"], rows)
    except ValueError:
        form.add_error(None, "Die Angaben konnten nicht gespeichert werden. Prüfe Namen, WLAN-Namen und Koordinaten.")
        return None
    if conflict:
        return _conflict(request)
    messages.success(request, message)
    return redirect("timeline:wifi_places")


def _conflict(request):
    return render(request, "timeline/wifi_conflict.html", {"message": CONFLICT_MESSAGE}, status=409)


@login_required
@require_safe
@never_cache
@sensitive_variables()
def wifi_places(request):
    _, rows = _read(request)
    groups = {}
    for row in rows:
        groups.setdefault(row["poi"], []).append(row)
    return render(request, "timeline/wifi_places.html", {
        "places": [_place_summary(group) for group in groups.values()],
    })


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
@sensitive_post_parameters()
@sensitive_variables()
def wifi_place_form(request, poi=None):
    revision, rows = _read(request)
    place = _place_summary(_find_place(rows, poi)) if poi else None
    initial = {"revision": revision}
    if place:
        initial.update(place, ssid="\n".join(place["wlan_names"]))
    form_class = PlaceForm if place else NewPlaceForm
    form = form_class(request.POST if request.method == "POST" else None, initial=initial)
    if form.is_valid():
        if form.cleaned_data["revision"] != revision:
            return _conflict(request)
        values = form.cleaned_data
        old_ssids = {_display_ssid(raw): raw for raw in _raw_ssids(place)} if place else {}
        raw_ssids = [old_ssids.get(ssid, f'"{ssid}"') for ssid in values["ssid"]]
        fields = {"name": values["name"], "ssid": raw_ssids[0], "home": values["home"], "pause": values["pause"]}
        if len(raw_ssids) > 1:
            fields["ssids"] = raw_ssids
        if fields["home"]:
            rows = [{**row, "home": False} for row in rows]
        if place:
            for index, row in enumerate(rows):
                if row["poi"] == place["poi"]:
                    updated_row = {**row, **fields}
                    if "ssids" not in fields:
                        updated_row.pop("ssids", None)
                    rows[index] = updated_row
        else:
            rows.append({
                **fields, **{key: values[key] for key in AREA_FIELDS},
                "id": str(uuid4()), "poi": str(uuid4()),
            })
        response = _save(request, form, rows, "Ort gespeichert.")
        if response is not None:
            return response
    return render(request, "timeline/wifi_form.html", {
        "form": form, "place": place, "place_fields": True, "area_fields": place is None,
        "title": "Ort bearbeiten" if place else "Ort anlegen",
        "save_label": "Ort speichern",
    })


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
@sensitive_post_parameters()
@sensitive_variables()
def wifi_area_form(request, poi, area_id=None):
    revision, rows = _read(request)
    group = _find_place(rows, poi)
    place = group[0]
    area = _find_area(group, area_id) if area_id else None
    single_location = area is not None and len(group) == 1 and not area["area"]
    form = AreaForm(
        request.POST if request.method == "POST" else None,
        initial={**(area or {}), "revision": revision},
    )
    if form.is_valid():
        if form.cleaned_data["revision"] != revision:
            return _conflict(request)
        fields = {key: form.cleaned_data[key] for key in AREA_FIELDS}
        if area:
            rows = [{**row, **fields} if row["id"] == area["id"] else row for row in rows]
        else:
            rows.append({**place, **fields, "id": str(uuid4())})
        response = _save(request, form, rows, "Standort gespeichert." if single_location else "Bereich gespeichert.")
        if response is not None:
            return response
    title = "Bereich hinzufügen"
    if area:
        title = "Standort bearbeiten" if single_location else "Bereich bearbeiten"
    return render(request, "timeline/wifi_form.html", {
        "form": form, "place": place, "area_fields": True,
        "title": title,
        "save_label": "Standort speichern" if single_location else "Bereich speichern",
    })


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
@sensitive_post_parameters()
@sensitive_variables()
def wifi_delete(request, poi, area_id=None):
    revision, rows = _read(request)
    group = _find_place(rows, poi)
    place = _place_summary(group)
    area = _find_area(place["areas"], area_id) if area_id else None
    form = RevisionForm(
        request.POST if request.method == "POST" else None, initial={"revision": revision},
    )
    last_area = area is not None and len(group) == 1
    if form.is_valid():
        if form.cleaned_data["revision"] != revision:
            return _conflict(request)
        if not last_area:
            if area:
                rows = [row for row in rows if row["id"] != area["id"]]
            else:
                rows = [row for row in rows if row["poi"] != str(poi)]
            message = "Bereich gelöscht." if area else "Ort gelöscht."
            response = _save(request, form, rows, message)
            if response is not None:
                return response
    return render(request, "timeline/wifi_delete.html", {
        "form": form, "place": place, "area": area, "last_area": last_area,
        "title": "Bereich löschen" if area else "Ort löschen",
    })
