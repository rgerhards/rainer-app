from datetime import date

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import F
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from core.modules import module_active

from .forms import PersonalEntryForm, SharedEntryForm, SharedStopForm, TripDatesForm, TripShareForm, TripTitleForm
from .models import (
    Vacation, VacationComment, VacationCommentShare, VacationParticipant, VacationShare, VacationSharedText,
    VacationStop,
)
from .sharing import (
    OWNER, ROLE_LABELS, accessible_trips, can_edit, member_accounts,
    owned_comments, person_name, role_for, visible_comments,
)
from .trip_days import trip_days


SAFE_OR_POST = ["GET", "HEAD", "POST"]


def _trip(user, pk, *, write=False, owner=False, lock=False):
    trips = Vacation.objects.select_related("source")
    if lock:
        trips = trips.select_for_update(of=("self",))
    vacation = get_object_or_404(trips, pk=pk)
    role = role_for(vacation, user)
    if role is None or (owner and role != OWNER) or (write and role == VacationShare.Role.READ):
        raise Http404
    return vacation


def _shared_url(vacation, section=""):
    url = reverse("vacations:shared_detail", args=[vacation.pk])
    return f"{url}#{section}" if section else url


def _version_conflict(form, version):
    form.add_error(None, "Inzwischen wurde eine neue Fassung gespeichert. Vergleiche beide Fassungen vor dem Speichern.")
    form.data = form.data.copy()
    form.data["version"] = version


@login_required
@require_safe
@never_cache
def shared_detail(request, pk):
    vacation = _trip(request.user, pk)
    role = role_for(vacation, request.user)
    diary = request.GET.get("tagebuch", "gemeinsam")
    visible = visible_comments(vacation, request.user)
    personal = owned_comments(request.user).filter(pk__in=visible.values("pk")).prefetch_related(
        "shares__recipient",
    ).order_by(F("day").asc(nulls_first=True), "pk")
    groups = vacation.shared_texts.select_related("created_by", "updated_by", "stop")
    labels = list(groups.filter(kind=VacationSharedText.Kind.LABEL))
    common_comment = groups.filter(kind=VacationSharedText.Kind.COMMENT).first()
    stops = list(vacation.stops.filter(shared=True))
    stop_labels = {label.stop_id: label for label in labels if label.stop_id}
    for stop in stops:
        stop.common_label = stop_labels.get(stop.pk)
    together = list(groups.filter(kind=VacationSharedText.Kind.JOURNAL))
    together.extend(visible.filter(shares__isnull=False).distinct())
    together.sort(key=lambda item: (item.day or date.min, item.pk))
    for item in together:
        author = item.author if isinstance(item, VacationComment) else item.created_by
        item.author_name = person_name(author) if author else "Gelöschtes Konto"
    day_entries = [item for item in labels if item.day] + list(visible)
    shares = []
    participants = []
    if role == OWNER:
        shares = list(vacation.shares.select_related("recipient").order_by("recipient__username"))
        shares_by_recipient = {share.recipient_id: share for share in shares}
        participants = list(vacation.participants.select_related("person").order_by("person__username"))
        for participant in participants:
            participant.trip_share = shares_by_recipient.get(participant.person_id)
    return render(request, "vacations/shared_detail.html", {
        **trip_days(vacation, request.GET, day_entries, (), (), {}, timeline_enabled=False),
        "vacation": vacation,
        "role": role,
        "role_label": ROLE_LABELS[role],
        "owner_name": person_name(vacation.source.owner),
        "writable": can_edit(vacation, request.user),
        "shares": shares,
        "trip_sharing_form": TripShareForm(),
        "participants": participants,
        "common_comment": common_comment,
        "shared_stops": stops,
        "day_labels": [item for item in labels if item.day],
        "diary": diary,
        "personal": personal,
        "together": together,
        "share_scope": _SHARE_SCOPE,
    })


_SHARE_SCOPE = (
    "Der gemeinsame Reiseplan einschließlich ausdrücklich verknüpfter Atlas-Einträge ist sichtbar. "
    "Sichtbar werden Reiseziel oder Titel, Reisedaten, gemeinsame Stationen und gemeinsame Texte. "
    "Wer bearbeiten darf, kann auch Reiseunterlagen, geplante Unterkünfte, Stationen und Aufgaben ändern und löschen. "
    "Private Einträge, Originalquellen, Fotos, Unterkünfte, Rechnungen, Belege und Standortverläufe "
    "bleiben bei ihren jeweiligen Konten. Persönliche Texte und Standortverläufe haben eigene Freigaben."
)


def _named_recipient(username, user):
    return get_user_model().objects.filter(
        username=username, is_active=True, account__emergency=False,
    ).exclude(pk=user.pk).first()


@login_required
@require_POST
@never_cache
@transaction.atomic
def grant_share(request, pk):
    vacation = _trip(request.user, pk, owner=True, lock=True)
    form = TripShareForm(request.POST)
    if "share_id" in request.POST:
        share_id = request.POST["share_id"]
        if not share_id.isascii() or not share_id.isdecimal() or len(share_id) > 18:
            return HttpResponseBadRequest()
        share = get_object_or_404(vacation.shares, pk=share_id)
        role = request.POST.get("role")
        if role not in VacationShare.Role.values:
            return HttpResponseBadRequest()
        share.role = role
        share.save(update_fields=["role"])
        messages.success(request, "Recht gespeichert.")
        return redirect(_shared_url(vacation, "reisefreigaben"))
    if form.is_valid():
        recipient = _named_recipient(form.cleaned_data["username"], request.user)
        if recipient:
            _, created = vacation.shares.get_or_create(recipient=recipient, defaults={"role": form.cleaned_data["role"]})
            if created:
                messages.success(request, "Reisefreigabe gespeichert.")
            else:
                messages.info(request, "Diese Person hat bereits Reisezugriff. Das Recht lässt sich in der Freigabeliste ändern.")
            return redirect(_shared_url(vacation, "reisefreigaben"))
        form.add_error("username", "Wähle den Kontonamen einer anderen Person mit einem persönlichen Konto.")
    return render(request, "vacations/trip_share_form.html", {
        "vacation": vacation, "form": form, "share_scope": _SHARE_SCOPE,
    })


def _from_settings(request):
    return request.POST.get("next") == "settings" or not module_active(request.user, "vacations")


@login_required
@require_POST
@never_cache
@transaction.atomic
def manage_participants(request, pk):
    vacation = _trip(request.user, pk, owner=True, lock=True)
    if "remove" in request.POST:
        participant_id = request.POST["remove"]
        if not participant_id.isascii() or not participant_id.isdecimal() or len(participant_id) > 18:
            return HttpResponseBadRequest()
        participant = get_object_or_404(vacation.participants, pk=participant_id)
        vacation.shares.filter(recipient_id=participant.person_id).delete()
        participant.delete()
    else:
        username = request.POST.get("username", "").strip()
        person = _named_recipient(username, request.user) if len(username) <= 150 else None
        if not person:
            messages.error(request, "Wähle den Kontonamen einer anderen Person mit einem persönlichen Konto.")
        else:
            _, created = VacationParticipant.objects.get_or_create(vacation=vacation, person=person)
            if created:
                vacation.shares.get_or_create(recipient=person, defaults={"role": VacationShare.Role.WRITE})
    return redirect(_shared_url(vacation, "mitreisende"))


@login_required
@require_POST
@never_cache
@transaction.atomic
def revoke_share(request, pk):
    share = get_object_or_404(VacationShare, pk=pk, vacation__source__owner=request.user)
    vacation = _trip(request.user, share.vacation_id, owner=True, lock=True)
    vacation.shares.filter(pk=pk).delete()
    messages.success(request, "Reisefreigabe widerrufen.")
    return redirect("sharing_settings" if _from_settings(request) else _shared_url(vacation, "reisefreigaben"))


@login_required
@require_POST
@never_cache
@transaction.atomic
def revoke_comment_share(request, pk):
    share = get_object_or_404(VacationCommentShare, pk=pk, comment__author=request.user)
    comment = get_object_or_404(VacationComment.objects.select_for_update(), pk=share.comment_id)
    if comment.shares.filter(pk=pk).delete()[0]:
        VacationComment.objects.filter(pk=comment.pk).update(version=F("version") + 1)
    messages.success(request, "Textfreigabe widerrufen.")
    if _from_settings(request):
        return redirect("sharing_settings")
    return redirect("vacations:private_entry", comment_pk=share.comment_id)


@login_required
@require_http_methods(SAFE_OR_POST)
@never_cache
@transaction.atomic
def delete_trip(request, pk):
    vacation = _trip(request.user, pk, owner=True, lock=request.method == "POST")
    if request.method == "POST":
        vacation.delete()
        messages.success(request, "Reise gelöscht.")
        return redirect("vacations:overview")
    return render(request, "vacations/delete_trip.html", {"vacation": vacation})


@login_required
@require_http_methods(SAFE_OR_POST)
@never_cache
@transaction.atomic
def edit_trip(request, pk, field):
    vacation = _trip(request.user, pk, write=True, lock=request.method == "POST")
    if field == "titel":
        form_class, fields, version_field = TripTitleForm, ("destination",), "title_version"
        heading = "Reiseziel oder Titel ändern"
    elif field == "daten":
        form_class, fields, version_field = TripDatesForm, ("start_date", "end_date"), "dates_version"
        heading = "Reisedaten ändern"
    else:
        raise Http404
    version = getattr(vacation, version_field)
    previous = {field: getattr(vacation, field) for field in fields}
    current = None
    form = form_class(request.POST if request.method == "POST" else None, initial={**previous, "version": version})
    if request.method == "POST" and form.is_valid():
        if form.cleaned_data["version"] != version:
            current = form_class(initial={**previous, "version": version})
            _version_conflict(form, version)
        else:
            for name in fields:
                setattr(vacation, name, form.cleaned_data[name])
            if field == "daten":
                vacation.year = vacation.start_date.year if vacation.start_date else None
                fields += ("year",)
            vacation.version += 1
            setattr(vacation, version_field, version + 1)
            vacation.save(update_fields=[*fields, version_field, "version"])
            messages.success(request, "Reiseangaben gespeichert.")
            return redirect(_shared_url(vacation))
    return render(request, "vacations/shared_form.html", {
        "vacation": vacation, "heading": heading, "form": form, "current": current, "visible_to_members": True,
    }, status=409 if current else 200)


@login_required
@require_safe
@never_cache
def private_journal(request):
    trips = accessible_trips(request.user)
    entries = owned_comments(request.user).select_related("vacation", "guest_vacation").order_by(
        F("day").desc(nulls_last=True), "-pk",
    )
    return render(request, "vacations/private_journal.html", {
        "entries": entries, "active_trip_ids": set(trips.values_list("pk", flat=True)),
    })


@login_required
@require_http_methods(SAFE_OR_POST)
@never_cache
@transaction.atomic
def private_entry(request, pk=None, comment_pk=None):
    is_post = request.method == "POST"
    comment = None
    if comment_pk:
        comment = get_object_or_404(owned_comments(request.user), pk=comment_pk)
        pk = comment.trip_id
    trips = Vacation.objects.select_related("source")
    if is_post:
        trips = trips.select_for_update(of=("self",))
    vacation = trips.filter(pk=pk).first() if pk else None
    if vacation and role_for(vacation, request.user) is None:
        vacation = None
    if comment and is_post:
        comment = get_object_or_404(owned_comments(request.user).select_for_update(of=("self",)), pk=comment_pk)
    if not vacation and not comment:
        raise Http404
    members = list(member_accounts(vacation).exclude(pk=request.user.pk)) if vacation else []
    initial = {"version": comment.version if comment else 1}
    if comment:
        initial.update(kind=comment.kind, day=comment.day, text=comment.text)
    form = PersonalEntryForm(vacation, request.POST if is_post else None, initial=initial, members=members)
    current = None
    if is_post and request.POST.get("action") == "delete" and comment:
        comment.delete()
        messages.success(request, "Eintrag gelöscht.")
        return redirect("vacations:private_journal")
    if is_post and form.is_valid():
        data = form.cleaned_data
        if comment and data["version"] != comment.version:
            current = PersonalEntryForm(vacation, initial=initial)
            _version_conflict(form, comment.version)
            form.data.pop("recipients", None)
        else:
            if comment is None:
                comment = VacationComment(vacation=vacation, author=request.user)
            else:
                comment.version += 1
            for field in ("kind", "day", "text"):
                setattr(comment, field, data[field])
            comment.save()
            comment.shares.exclude(recipient_id__in=data["recipients"]).delete()
            previous = set(str(pk) for pk in comment.shares.values_list("recipient_id", flat=True))
            VacationCommentShare.objects.bulk_create(
                VacationCommentShare(comment=comment, recipient_id=recipient)
                for recipient in data["recipients"] if recipient not in previous
            )
            messages.success(request, "Persönlicher Eintrag gespeichert.")
            return redirect(
                f"{_shared_url(vacation)}?tagebuch=meine#reisetagebuch" if vacation else "vacations:private_journal",
            )
    return render(request, "vacations/private_entry.html", {
        "vacation": vacation, "entry": comment, "form": form, "current": current, "members": members,
        "recipients": comment.shares.select_related("recipient") if comment else (),
    }, status=409 if current else 200)


@login_required
@require_http_methods(SAFE_OR_POST)
@never_cache
@transaction.atomic
def shared_entry(request, pk, kind=None, entry_pk=None, stop_pk=None):
    is_post = request.method == "POST"
    vacation = _trip(request.user, pk, write=True, lock=is_post)
    entries = vacation.shared_texts.select_related("updated_by")
    entry, target_day = None, None
    stop = get_object_or_404(vacation.stops, pk=stop_pk, shared=True) if stop_pk else None
    if entry_pk:
        entry = get_object_or_404(entries, pk=entry_pk)
        kind, stop = entry.kind, entry.stop
        if kind == VacationSharedText.Kind.LABEL:
            target_day = entry.day
    if kind not in VacationSharedText.Kind.values:
        raise Http404
    if kind == VacationSharedText.Kind.COMMENT and not entry:
        entry = entries.filter(kind=kind).first()
    if stop and not entry:
        entry = entries.filter(kind=kind, stop=stop).first()
    if not is_post and entry and not entry_pk:
        return redirect("vacations:shared_entry_edit", pk=pk, entry_pk=entry.pk)
    initial = {"version": entry.version if entry else 1}
    if entry:
        initial.update(text=entry.text, day=entry.day)
    form = SharedEntryForm(
        vacation, kind, request.POST if is_post else None, initial=initial, stop=stop, target_day=target_day,
    )
    current = None
    if is_post and form.is_valid():
        data = form.cleaned_data
        day = target_day or data.get("day")
        existing_label = (
            entries.filter(kind=kind, day=day, stop__isnull=True).first()
            if kind == VacationSharedText.Kind.LABEL and day and not entry else None
        )
        if (entry and not entry_pk) or (entry and data["version"] != entry.version) or existing_label:
            entry = entry or existing_label
            current = SharedEntryForm(vacation, kind, initial={"text": entry.text, "day": entry.day},
                                      stop=entry.stop, target_day=entry.day if existing_label else target_day)
            _version_conflict(form, entry.version)
        else:
            if not entry:
                entry = VacationSharedText(vacation=vacation, kind=kind, stop=stop, created_by=request.user)
            else:
                entry.version += 1
            entry.text = data["text"]
            entry.day = day
            entry.updated_by = request.user
            entry.save()
            entry.revisions.create(version=entry.version, day=entry.day, text=entry.text, author=request.user)
            messages.success(request, "Gemeinsamer Text gespeichert.")
            return redirect(_shared_url(vacation, "reisetagebuch" if kind == "journal" else "gemeinsame-reise"))
    return render(request, "vacations/shared_form.html", {
        "vacation": vacation, "heading": VacationSharedText.Kind(kind).label, "form": form, "current": current,
        "entry": entry, "stop": stop, "target_day": target_day, "visible_to_members": True,
        "save_url": reverse("vacations:shared_entry_edit", args=[pk, entry.pk]) if current else "",
    }, status=409 if current else 200)


@login_required
@require_http_methods(SAFE_OR_POST)
@never_cache
@transaction.atomic
def shared_stop(request, pk, stop_pk=None):
    vacation = _trip(request.user, pk, write=True, lock=request.method == "POST")
    stop = get_object_or_404(vacation.stops, pk=stop_pk, shared=True) if stop_pk else None
    form = SharedStopForm(
        request.POST if request.method == "POST" else None, instance=stop,
        initial={"version": stop.version if stop else 1},
    )
    current = None
    if request.method == "POST" and form.is_valid():
        saved = VacationStop.objects.filter(pk=stop_pk, vacation=vacation, shared=True).first() if stop else None
        if saved and form.cleaned_data["version"] != saved.version:
            current = SharedStopForm(instance=saved)
            _version_conflict(form, saved.version)
        elif request.POST.get("action") == "delete":
            if not stop:
                return HttpResponseBadRequest()
            stop.delete()
            return redirect(_shared_url(vacation, "gemeinsame-reise"))
        else:
            stop = form.save(commit=False)
            stop.vacation = vacation
            stop.shared = True
            stop.version = saved.version + 1 if saved else 1
            stop.save()
            messages.success(request, "Gemeinsame Station gespeichert.")
            return redirect(_shared_url(vacation, "gemeinsame-reise"))
    return render(request, "vacations/shared_form.html", {
        "vacation": vacation, "heading": "Gemeinsame Station bearbeiten" if stop else "Gemeinsame Station anlegen",
        "form": form, "current": current, "station": stop, "visible_to_members": True,
    }, status=409 if current else 200)
