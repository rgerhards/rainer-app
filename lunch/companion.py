"""Authenticated mobile views for the private 0.5 companion."""
import json
from datetime import date, datetime, time, timedelta
from hashlib import sha256
from itertools import chain

from django.apps import apps
from django.db import transaction
from django.db.models import Prefetch, Q
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods

from .mobile import _device, _error, _json, _lock_device_account, _uuid
from .models import LocationDiaryPoint, MobileTripReceipt


@never_cache
@require_GET
def today(request):
    device = _device(request)
    if not device:
        return _error("unauthorized", 401)
    day = timezone.localdate()
    start = timezone.make_aware(datetime.combine(day, time.min))
    points = LocationDiaryPoint.objects.filter(
        account=device.account, recorded_at__gte=start, recorded_at__lt=start + timedelta(days=1),
    ).order_by("recorded_at", "pk")
    segments = []
    if apps.is_installed("timeline"):
        from timeline.modes import day_segments
        segments = day_segments(device.account, day)
    return JsonResponse({"date": day, "segments": segments, "points": [
        {"id": p.point_id, "time": int(p.recorded_at.timestamp() * 1000), "lat": p.latitude,
         "lon": p.longitude, "accuracy": p.accuracy, "session": p.session_id, "missed": p.missed}
        for p in points.iterator()
    ]})


@never_cache
@require_GET
def drive(request):
    device = _device(request)
    if not device:
        return _error("unauthorized", 401)
    if not apps.is_installed("timeline"):
        return _error("unavailable", 404)
    from timeline.ev_models import DrivePlan
    from .cards import annotate_stops
    plan = DrivePlan.objects.filter(owner=device.account).values_list("payload", flat=True).first()
    if not plan:
        return JsonResponse({"route": [], "stops": []})
    annotate_stops(device.account, chain.from_iterable(
        item["stops"] for item in (plan, *plan.get("alternatives", []))
    ))
    response = JsonResponse(plan, json_dumps_params={"separators": (",", ":"), "ensure_ascii": False})
    if len(response.content) > 16 * 1024 * 1024:
        return _error("too_large", 413)
    return response


def _add_trip_item(account, data):
    from vacations.forms import VacationCreateForm
    from vacations.models import Vacation, VacationComment
    from vacations.sharing import role_for
    from vacations.views import _save_manual_entry
    request_id = _uuid(data.get("request_id"))
    digest = sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    receipt = MobileTripReceipt.objects.filter(account=account, request_id=request_id).first()
    if receipt:
        if receipt.digest != digest:
            return _error("conflict", 409)
        return JsonResponse({"ok": True, "id": receipt.trip_id})
    comment = data.get("comment", "")
    if not isinstance(comment, str) or len(comment) > 4000 or "\x00" in comment:
        raise ValueError
    comment = comment.strip()
    day = None
    if "id" in data:
        if type(data["id"]) is not int or not 0 < data["id"] < 2**63 or not comment:
            raise ValueError
        private_note = data.get("private_note") is True
        trip = Vacation.objects.select_for_update().filter(pk=data["id"], status=Vacation.Status.CONFIRMED).first()
        if not trip or not role_for(trip, account.user) or (not private_note and trip.source.owner_id != account.user_id):
            if not private_note:
                raise ValueError
            trip = None
        if data.get("date"):
            day = date.fromisoformat(data["date"])
            if trip and (not trip.start_date or day < trip.start_date or (trip.end_date and day > trip.end_date)):
                if not private_note:
                    raise ValueError
                trip = None
    else:
        if not all(isinstance(data.get(key, ""), str) for key in ("title", "start", "end")):
            raise ValueError
        form = VacationCreateForm({"destination": data.get("title"), "start_date": data.get("start"),
                                   "end_date": data.get("end")})
        if not form.is_valid():
            raise ValueError
        trip = _save_manual_entry(account.user, form)
    if comment:
        VacationComment.objects.create(
            vacation=trip, author=account.user, kind=VacationComment.Kind.JOURNAL, day=day, text=comment,
        )
    trip_id = trip.pk if trip else 0
    MobileTripReceipt.objects.create(account=account, request_id=request_id, digest=digest, trip_id=trip_id)
    return JsonResponse({"ok": True, "id": trip_id})


@csrf_exempt
@never_cache
@require_http_methods(["GET", "POST"])
def trips(request):
    device = _device(request)
    if not device:
        return _error("unauthorized", 401)
    if not apps.is_installed("vacations"):
        return _error("unavailable", 404)
    from vacations.models import Vacation, VacationComment
    from vacations.sharing import ROLE_LABELS, accessible_trips, person_name, role_for
    if request.method == "GET":
        if request.GET.get("shared") == "1":
            owner = device.account.user
            rows = accessible_trips(owner).filter(status=Vacation.Status.CONFIRMED).filter(
                Q(shares__isnull=False) | ~Q(source__owner=owner),
            ).select_related("source__owner").prefetch_related("shares__recipient").distinct()
            return JsonResponse({"trips": [
                {"id": trip.pk, "title": trip.destination, "start": trip.start_date, "end": trip.end_date,
                 "owner": person_name(trip.source.owner),
                 "owned": trip.source.owner_id == owner.pk,
                 "access": ROLE_LABELS.get(role_for(trip, owner), ""),
                 "recipients": [
                     person_name(share.recipient) for share in trip.shares.all()
                 ] if trip.source.owner_id == owner.pk else [],
                 "web": reverse("vacations:shared_detail", args=[trip.pk])}
                for trip in rows
            ]})
        rows = Vacation.objects.filter(source__owner_id=device.account.user_id,
            status=Vacation.Status.CONFIRMED, shares__isnull=True).prefetch_related(Prefetch(
                "comments", queryset=VacationComment.objects.filter(author_id=device.account.user_id),
            ))
        return JsonResponse({"trips": [
            {"id": t.pk, "title": t.destination, "start": t.start_date, "end": t.end_date,
             "comments": [{"date": c.day, "comment": c.text} for c in t.comments.all()]}
            for t in rows
        ]})
    try:
        data = _json(request, 32_000)
        with transaction.atomic():
            account = _lock_device_account(device)
            if not account:
                return _error("unauthorized", 401)
            return _add_trip_item(account, data)
    except (ValueError, TypeError, OverflowError):
        return _error("invalid", 400)
