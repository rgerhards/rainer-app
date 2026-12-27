from datetime import datetime
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from core.modules import module_active

from .location_access import confirmed_days, outgoing_location_shares, trip_window
from .location_forms import LocationScopeForm
from .location_geometry import (
    LocationScopeTooLarge, preview_revision, preview_sections, received_geometry,
)
from .location_models import VacationLocationDay, VacationLocationShare
from .models import Vacation
from .sharing import OWNER, member_accounts, person_name, role_for


_PREVIEW_SALT = "vacations.location.preview"


def _trip(user, pk, *, lock=False):
    if not module_active(user, "vacations"):
        raise Http404
    queryset = Vacation.objects.select_related("source").defer("source__text")
    if lock:
        queryset = queryset.select_for_update(of=("self",))
    vacation = get_object_or_404(queryset, pk=pk)
    if role_for(vacation, user) is None:
        raise Http404
    return vacation


def _back_url(vacation, user):
    name = "vacations:detail" if role_for(vacation, user) == OWNER else "vacations:shared_detail"
    return reverse(name, args=[vacation.pk])


def _available_recipients(vacation, user):
    return member_accounts(vacation).exclude(pk=user.pk).exclude(
        pk__in=VacationLocationShare.objects.filter(vacation=vacation, owner=user).values("recipient_id"),
    )


def _membership(vacation):
    return sorted(vacation.shares.values_list("recipient_id", "pk"))


def _describe_share(share):
    zone = ZoneInfo(share.time_zone)
    starts_at, ends_at = trip_window(share.vacation, zone, share.starts_at, share.ends_at)
    return {
        "share": share, "sender": person_name(share.owner), "recipient": person_name(share.recipient),
        "chosen_days": [row.day for row in share.days.all()],
        "total_days": len(confirmed_days(starts_at, ends_at, zone)),
    }


def _incoming(vacation, user):
    return VacationLocationShare.objects.filter(
        vacation=vacation, recipient=user, owner_id__in=member_accounts(vacation).values("pk"),
    ).select_related("owner", "recipient", "vacation").prefetch_related("days")


@never_cache
@login_required
@require_safe
def manage(request, pk):
    vacation = _trip(request.user, pk)
    can_share = module_active(request.user, "timeline")
    incoming = [_describe_share(share) for share in _incoming(vacation, request.user).defer("segments")]
    outgoing = [
        _describe_share(share) for share in outgoing_location_shares(request.user).filter(vacation=vacation)
    ]
    return render(request, "vacations/location_manage.html", {
        "vacation": vacation, "back_url": _back_url(vacation, request.user),
        "incoming": incoming, "outgoing": outgoing, "can_share": can_share,
        "has_recipients": can_share and _available_recipients(vacation, request.user).exists(),
    })


@never_cache
@login_required
@require_safe
@sensitive_variables()
def received(request, pk, share_pk):
    vacation = _trip(request.user, pk)
    share = get_object_or_404(_incoming(vacation, request.user), pk=share_pk)
    return render(request, "vacations/location_received.html", {
        "vacation": vacation, **_describe_share(share), "geometry": received_geometry(share),
    })


def _edit_share(vacation, user, share_pk):
    if share_pk is None:
        return None
    return get_object_or_404(VacationLocationShare.objects.select_related("recipient").filter(
        vacation=vacation, owner=user, recipient_id__in=member_accounts(vacation).values("pk"),
    ), pk=share_pk)


def _render_scope(request, vacation, share, form, *, status=200):
    return render(request, "vacations/location_scope.html", {
        "vacation": vacation, "form": form, "share": share,
    }, status=status)


@never_cache
@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@sensitive_post_parameters()
@sensitive_variables()
def edit(request, pk, share_pk=None):
    vacation = _trip(request.user, pk)
    if not module_active(request.user, "timeline"):
        raise Http404
    share = _edit_share(vacation, request.user, share_pk)
    recipients = [share.recipient] if share else list(_available_recipients(vacation, request.user))
    if not recipients:
        return redirect("vacations:location-sharing", pk)
    form = LocationScopeForm(vacation, share, request.POST if request.method == "POST" else None)
    if not form.is_bound or not form.is_valid():
        return _render_scope(request, vacation, share, form)
    start, end, zone, days = (form.cleaned_data[key] for key in ("starts_at", "ends_at", "time_zone", "days"))
    try:
        sections = preview_sections(vacation, request.user, start, end, zone)
    except LocationScopeTooLarge:
        form.add_error(None, "Für diesen Zeitraum gibt es zu viele Abschnitte. Wähle einen kürzeren Zeitraum.")
        return _render_scope(request, vacation, share, form)
    token = signing.dumps([
        request.user.pk, vacation.pk, share_pk, share.version if share else None,
        start.isoformat(), end.isoformat(), zone.key, preview_revision(sections),
        _membership(vacation), [user.pk for user in recipients],
    ], salt=_PREVIEW_SALT)
    selected_days = set(share.days.values_list("day", flat=True)) if share else set(days)
    selected_refs = {(kind, tuple(tuple(ref) for ref in refs)) for kind, refs in share.segments} if share else set()
    day_groups = {day: [] for day in days}
    for section in sections:
        kind, refs = section["references"]
        section["selected"] = (kind, tuple(tuple(ref) for ref in refs)) in selected_refs
        day_groups[section["day"]].append(section)
    return render(request, "vacations/location_preview.html", {
        "vacation": vacation, "share": share, "token": token,
        "starts_at": start.astimezone(zone), "ends_at": end.astimezone(zone), "zone": zone.key,
        "recipients": [(user.pk, person_name(user)) for user in recipients],
        "day_groups": [(day, day in selected_days, items) for day, items in day_groups.items()],
        "sections": {section["key"]: section["coordinates"] for section in sections},
    })


def _restart(request, vacation, share, message):
    messages.error(request, message)
    if share:
        return redirect("vacations:location-edit", vacation.pk, share.pk)
    return redirect("vacations:location-new", vacation.pk)


@never_cache
@login_required
@require_POST
@sensitive_post_parameters()
@sensitive_variables()
@transaction.atomic
def confirm(request, pk, share_pk=None):
    # Serialize scope assignments by data owner, including assignments in other trips.
    get_user_model().objects.select_for_update(no_key=True).only("id").get(pk=request.user.pk)
    vacation = _trip(request.user, pk, lock=True)
    if not module_active(request.user, "timeline"):
        raise Http404
    share = _edit_share(vacation, request.user, share_pk)
    try:
        owner_id, vacation_id, edit_id, version, start, end, zone, preview, membership, seen = signing.loads(
            request.POST.get("preview", ""), salt=_PREVIEW_SALT, max_age=1800,
        )
    except signing.BadSignature:
        return _restart(request, vacation, share, "Die Vorschau ist abgelaufen. Zeige sie vor der Freigabe erneut an.")
    if (owner_id, vacation_id, edit_id, version) != (
        request.user.pk, vacation.pk, share_pk, share.version if share else None,
    ):
        return _restart(request, vacation, share, "Die Freigabe hat sich geändert. Prüfe den aktuellen Umfang.")
    if [tuple(row) for row in membership] != _membership(vacation):
        return _restart(request, vacation, share, "Die Reisegruppe hat sich geändert. Prüfe die Empfänger erneut.")
    start, end, zone = datetime.fromisoformat(start), datetime.fromisoformat(end), ZoneInfo(zone)
    if trip_window(vacation, zone, start, end) != (start, end):
        return _restart(request, vacation, share, "Der Reisezeitraum hat sich geändert. Prüfe die Reisedaten.")
    days_by_iso = {day.isoformat(): day for day in confirmed_days(start, end, zone)}
    checked_days = {days_by_iso[day] for day in request.POST.getlist("day") if day in days_by_iso}
    if share and not checked_days:
        share.delete()
        messages.success(request, "Standortfreigabe widerrufen.")
        return redirect("vacations:location-sharing", pk)
    try:
        sections = preview_sections(vacation, request.user, start, end, zone)
    except LocationScopeTooLarge:
        return _restart(request, vacation, share, "Der Verlauf hat sich geändert. Erstelle eine neue Vorschau.")
    if preview_revision(sections) != preview:
        return _restart(request, vacation, share, "Der Verlauf hat sich geändert. Erstelle eine neue Vorschau.")
    keys = set(request.POST.getlist("section"))
    references = [
        item["references"] for item in sections if item["day"] in checked_days and item["key"] in keys
    ]
    if not references and not share:
        return _restart(request, vacation, share, "Markiere die Abschnitte, die zu dieser Reise gehören.")
    if not references:
        share.delete()
        messages.success(request, "Standortfreigabe widerrufen.")
        return redirect("vacations:location-sharing", pk)
    if share:
        recipients = [share.recipient]
    else:
        selected = set(request.POST.getlist("recipient"))
        recipients = [user for user in _available_recipients(vacation, request.user) if str(user.pk) in selected]
        if not selected or len(recipients) != len(selected) or selected - {str(user_id) for user_id in seen}:
            return _restart(request, vacation, share, "Wähle die Personen aus, die den Verlauf sehen dürfen.")
    for user in recipients:
        location_share = share or VacationLocationShare(vacation=vacation, owner=request.user, recipient=user)
        location_share.starts_at = start
        location_share.ends_at = end
        location_share.time_zone = zone.key
        location_share.segments = references
        if share:
            location_share.version += 1
        location_share.save()
        location_share.days.all().delete()
        VacationLocationDay.objects.bulk_create(
            VacationLocationDay(share=location_share, day=day) for day in checked_days
        )
    messages.success(request, "Standortfreigabe gespeichert.")
    return redirect("vacations:location-sharing", pk)


@never_cache
@login_required
@require_POST
@transaction.atomic
def revoke(request, pk, share_pk=None):
    vacation = get_object_or_404(Vacation.objects.select_for_update().only("pk"), pk=pk)
    shares = VacationLocationShare.objects.filter(vacation=vacation, owner=request.user)
    if share_pk is not None:
        shares = shares.filter(pk=share_pk)
    deleted, _ = shares.delete()
    if not deleted:
        raise Http404
    messages.success(request, "Standortfreigabe widerrufen.")
    if request.POST.get("next") == "settings" or not module_active(request.user, "vacations"):
        return redirect("sharing_settings")
    return redirect("vacations:location-sharing", pk)
