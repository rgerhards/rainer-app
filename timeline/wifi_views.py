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
CONFLICT_MESSAGE = "Die WLAN-Orte wurden inzwischen geändert. Öffne den aktuellen Stand und wiederhole deine Änderung."


def _read(request):
    if not apps.is_installed("lunch"):
        raise Http404
    from lunch.wifi_places import read_places

    return read_places(request.account)


def _display_ssid(raw):
    if len(raw) >= 2 and raw.startswith('"') and raw.endswith('"'):
        return raw[1:-1]
    return raw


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
        form.add_error(None, "Die Angaben konnten nicht gespeichert werden. Prüfe Namen, WLAN-Name und Koordinaten.")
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
        if row["poi"] not in groups:
            groups[row["poi"]] = {**row, "ssid": _display_ssid(row["ssid"]), "areas": []}
        groups[row["poi"]]["areas"].append(row)
    return render(request, "timeline/wifi_places.html", {"places": list(groups.values())})


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
@sensitive_post_parameters()
@sensitive_variables()
def wifi_place_form(request, poi=None):
    revision, rows = _read(request)
    place = _find_place(rows, poi)[0] if poi else None
    initial = {"revision": revision}
    if place:
        initial.update(place, ssid=_display_ssid(place["ssid"]))
    form_class = PlaceForm if place else NewPlaceForm
    form = form_class(request.POST if request.method == "POST" else None, initial=initial)
    if form.is_valid():
        if form.cleaned_data["revision"] != revision:
            return _conflict(request)
        values = form.cleaned_data
        old_ssid = place["ssid"] if place else None
        raw_ssid = f'"{values["ssid"]}"'
        if old_ssid and _display_ssid(old_ssid) == values["ssid"]:
            raw_ssid = old_ssid
        fields = {"name": values["name"], "ssid": raw_ssid, "home": values["home"], "pause": values["pause"]}
        if fields["home"]:
            rows = [{**row, "home": False} for row in rows]
        if place:
            rows = [{**row, **fields} if row["poi"] == place["poi"] else row for row in rows]
        else:
            rows.append({
                **fields, **{key: values[key] for key in AREA_FIELDS},
                "id": str(uuid4()), "poi": str(uuid4()),
            })
        response = _save(request, form, rows, "WLAN-Ort gespeichert.")
        if response is not None:
            return response
    return render(request, "timeline/wifi_form.html", {
        "form": form, "place": place, "place_fields": True, "area_fields": place is None,
        "title": "WLAN-Ort bearbeiten" if place else "WLAN-Ort anlegen",
        "save_label": "WLAN-Ort speichern",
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
        response = _save(request, form, rows, "Bereich gespeichert.")
        if response is not None:
            return response
    return render(request, "timeline/wifi_form.html", {
        "form": form, "place": place, "area_fields": True,
        "title": "Bereich bearbeiten" if area else "Bereich hinzufügen",
        "save_label": "Bereich speichern",
    })


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
@sensitive_post_parameters()
@sensitive_variables()
def wifi_delete(request, poi, area_id=None):
    revision, rows = _read(request)
    group = _find_place(rows, poi)
    area = _find_area(group, area_id) if area_id else None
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
            message = "Bereich gelöscht." if area else "WLAN-Ort gelöscht."
            response = _save(request, form, rows, message)
            if response is not None:
                return response
    return render(request, "timeline/wifi_delete.html", {
        "form": form, "place": group[0], "area": area, "last_area": last_area,
        "title": "Bereich löschen" if area else "WLAN-Ort löschen",
    })
