"""Insert bookings into private travel drafts, without replacing user edits."""
import hashlib
import json
import re

from django.db import transaction
from django.http import JsonResponse, UnreadablePostError
from django.views.decorators.http import require_POST

from core.agents import agent_endpoint, json_error

from .itinerary_forms import ItineraryForm, StageForm
from .models import BookingReceipt, Itinerary, PlanningDraft

FLIGHT = {"start_date", "end_date", "arrival_place", "departure_place",
          "arrival_flight_number", "departure_flight_number"}
HOTEL = {"title", "check_in", "check_out"}


def booking_form(kind, fields):
    if not isinstance(fields, dict):
        return None
    if kind == "flight":
        required = FLIGHT
        allowed = required | {"arrival_details", "departure_details", "goal", "roundtrip"}
    elif kind == "hotel":
        required = HOTEL
        allowed = required | {"notes", "link"}
    else:
        return None
    if not required <= fields.keys() <= allowed:
        return None
    for key, value in fields.items():
        if key == "roundtrip":
            if not isinstance(value, bool):
                return None
        elif not isinstance(value, str) or (key in required and not value.strip()):
            return None
        elif key in ("start_date", "end_date", "check_in", "check_out"):
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                return None
    if kind == "flight":
        return ItineraryForm({**fields, "flight": True})
    return StageForm({**fields, "lodging": fields["title"], "day": fields["check_in"]})


@agent_endpoint("vacations.booking_import")
@require_POST
def booking_import(request, pk):
    if request.content_type != "application/json":
        return json_error("invalid_request", 415)
    try:
        body = request.read(65537)
        if len(body) > 65536:
            return json_error("too_large", 413)
        data = json.loads(body.decode("utf-8"))
        if not isinstance(data, dict) or set(data) != {"kind", "booking_id", "fields"}:
            return json_error("invalid_fields", 400)
        key = data["booking_id"]
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", key):
            return json_error("invalid_booking_id", 400)
        content = json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
    except (ValueError, RecursionError, UnreadablePostError):
        return json_error("invalid_json", 400)
    form = booking_form(data["kind"], data["fields"])
    if form is None or not form.is_valid():
        return json_error("invalid_fields", 400)
    digest = hashlib.sha256(content).hexdigest()
    with transaction.atomic():
        draft = PlanningDraft.objects.select_for_update().filter(
            pk=pk, space__owner=request.agent_user
        ).first()
        if not draft:
            return json_error("not_found", 404)
        if draft.vacation_id or draft.shares.exists():
            return json_error("private_draft_required", 409)
        receipt = BookingReceipt.objects.filter(draft=draft, key=key).first()
        if receipt:
            if receipt.digest != digest:
                return json_error("booking_conflict", 409)
            return JsonResponse({"created": False})
        obj = form.save(commit=False)
        obj.draft = draft
        if data["kind"] == "flight":
            if Itinerary.objects.filter(draft=draft).exists():
                return json_error("plan_exists", 409)
        else:
            if draft.stages.filter(lodging=obj.lodging, check_in=obj.check_in,
                                   check_out=obj.check_out).exists():
                return json_error("stay_exists", 409)
            last = draft.stages.order_by("-position").first()
            obj.position = min(last.position + 1, 2147483647) if last else 0
        obj.save(force_insert=True)
        BookingReceipt.objects.create(draft=draft, key=key, digest=digest)
    return JsonResponse({"created": True}, status=201)
