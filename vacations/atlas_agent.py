"""Reiseatlas-API für Agenten mit auf Eigentümer begrenztem Zugriff."""
import json
import math
import re

from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse, UnreadablePostError
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.agents import agent_endpoint, json_error

from .atlas_forms import EntryForm
from .models import AtlasEntry, Destination, PlanningDraft, Vacation


READ_SCOPE = "vacations.atlas_read"
WRITE_SCOPE = "vacations.atlas_write"
MAX_BYTES = 64 * 1024
ENTRY_FIELDS = ("title", "kind", "body", "source", "latitude", "longitude", "climate", "day")


def _destinations(user):
    return Destination.objects.filter(owner=user).order_by("pk")


def _vacations(user):
    return Vacation.objects.filter(source__owner=user).order_by("pk")


def _entries(user):
    return AtlasEntry.objects.filter(
        Q(destination_id__in=_destinations(user)) | Q(vacation_id__in=_vacations(user))
    ).order_by("pk")


def _is_positive_integer(value):
    return type(value) is int and value > 0


def _is_number(value):
    return (type(value) is int and value.bit_length() <= 53) or (
        type(value) is float and math.isfinite(value)
    )


def _valid_fields(data):
    for field in ("title", "kind", "body", "source"):
        if field in data and not isinstance(data[field], str):
            return False
    for field in ("latitude", "longitude"):
        if data.get(field) is not None and not _is_number(data[field]):
            return False
    climate = data.get("climate")
    if "climate" in data and (not isinstance(climate, list) or not all(map(_is_number, climate))):
        return False
    day = data.get("day")
    return day is None or (
        isinstance(day, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day) is not None
    )


def _payload(request, extra_fields):
    if request.content_type != "application/json":
        return None, json_error("invalid_request", 415, "Content-Type application/json erwartet.")
    try:
        body = request.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            return None, json_error("too_large", 413)
        data = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError, UnreadablePostError):
        return None, json_error("invalid_json", 400)
    if (not isinstance(data, dict) or data.keys() - {*ENTRY_FIELDS, *extra_fields}
            or not _valid_fields(data)):
        return None, json_error("invalid_fields", 400)
    return data, None


def _form_error(form):
    # Unbekannte Auswahlwerte können im Fehlertext vorkommen. Nur Fehlercodes ausgeben.
    return JsonResponse({"errors": {
        field: [error.code or "invalid" for error in errors]
        for field, errors in form.errors.as_data().items()
    }}, status=400)


@agent_endpoint(READ_SCOPE)
@require_GET
def catalog(request):
    user = request.agent_user
    destinations = list(_destinations(user).values("id", "title", "description", "parent_id"))
    own_ids = {row["id"] for row in destinations}
    ideas = {
        idea["space_id"]: idea
        for idea in PlanningDraft.objects.filter(space_id__in=own_ids).values(
            "space_id", "show_as_guide", "focus"
        )
    }
    for row in destinations:
        idea = ideas.get(row["id"])
        row["is_idea"] = bool(idea)
        row["as_guide"] = bool(idea and idea["show_as_guide"])
        row["focus"] = idea["focus"] if idea else []
        if row["parent_id"] not in own_ids:
            row["parent_id"] = None
    entries = list(_entries(user).values("id", "destination_id", "vacation_id", "version", *ENTRY_FIELDS))
    for row in entries:
        for field in ("latitude", "longitude"):
            if row[field] is not None:
                row[field] = float(row[field])
    return JsonResponse({
        "destinations": destinations,
        "vacations": list(_vacations(user).values("id", "destination", "start_date", "end_date")),
        "entries": entries,
    })


@agent_endpoint(WRITE_SCOPE)
@require_POST
def create(request):
    data, error = _payload(request, ("destination_id", "vacation_id"))
    if error is not None:
        return error
    destination_id = data.pop("destination_id", None)
    vacation_id = data.pop("vacation_id", None)
    if (destination_id is None) == (vacation_id is None):
        return json_error("invalid_parent", 400)
    field, parent_id, parents = (
        ("destination", destination_id, _destinations(request.agent_user))
        if destination_id is not None
        else ("vacation", vacation_id, _vacations(request.agent_user))
    )
    if not _is_positive_integer(parent_id):
        return json_error("invalid_parent", 400)
    with transaction.atomic():
        parent = parents.select_for_update().filter(pk=parent_id).first()
        if parent is None:
            return json_error("not_found", 404)
        form = EntryForm(data, instance=AtlasEntry(**{field: parent}))
        if not form.is_valid():
            return _form_error(form)
        entry = form.save()
    return JsonResponse({"id": entry.pk, "version": entry.version}, status=201)


@agent_endpoint(WRITE_SCOPE)
@require_http_methods(["PATCH"])
def update(request, pk):
    data, error = _payload(request, ("version",))
    if error is not None:
        return error
    version = data.pop("version", None)
    if not _is_positive_integer(version):
        return json_error("invalid_version", 400)
    if not data:
        return json_error("invalid_fields", 400)
    with transaction.atomic():
        entry = _entries(request.agent_user).select_for_update().filter(pk=pk).first()
        if entry is None:
            return json_error("not_found", 404)
        if entry.version != version:
            return json_error("version_conflict", 409)
        values = {field: getattr(entry, field) for field in ENTRY_FIELDS}
        values.update(data)
        form = EntryForm(values, instance=entry)
        if not form.is_valid():
            return _form_error(form)
        entry.version += 1
        form.save()
    return JsonResponse({"id": entry.pk, "version": entry.version})
