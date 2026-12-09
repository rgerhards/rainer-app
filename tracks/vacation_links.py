from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from vacations.models import Vacation

from .models import Track, TrackVacationAssignment


def available_vacations(owner):
    return Vacation.objects.filter(
        source__owner=owner, status__in=[Vacation.Status.CONFIRMED, Vacation.Status.PENDING],
    )


def track_dates(track_start, track_end):
    start = timezone.localdate(track_start)
    end = max(start, timezone.localdate(track_end)) if track_end else start
    return start, end


def vacation_suggestions(vacations, track_start, track_end):
    if not track_start:
        return vacations.none()
    start, end = track_dates(track_start, track_end)
    return vacations.filter(start_date__lte=end).filter(
        Q(end_date__gte=start) | Q(end_date__isnull=True, start_date__gte=start),
    )


@transaction.atomic
def assign_vacations(owner, *, apply):
    tracks = Track.objects.filter(owner=owner).only("started_at", "ended_at").order_by("pk")
    vacations = available_vacations(owner).filter(start_date__isnull=False).only(
        "start_date", "end_date",
    ).order_by("pk")
    if apply:
        # Match the import's account lock and the manual review's track-before-vacation order.
        get_user_model().objects.select_for_update().get(pk=owner.pk)
        tracks = tracks.select_for_update()
        vacations = vacations.select_for_update(of=("self",))
    tracks = list(tracks)
    periods = [(trip.pk, trip.start_date, trip.end_date or trip.start_date) for trip in vacations]
    assignments = {
        row.track_id: row
        for row in TrackVacationAssignment.objects.filter(track__owner=owner)
    }

    counts = dict.fromkeys(("manual", "ambiguous", "unmatched", "unchanged"), 0)
    create, update, remove = [], [], []
    now = timezone.now()
    for track in tracks:
        assignment = assignments.get(track.pk)
        if assignment and not assignment.automatic:
            counts["manual"] += 1
            continue

        vacation_id = None
        ambiguous = False
        if track.started_at:
            start, end = track_dates(track.started_at, track.ended_at)
            matches = [(pk, first, last) for pk, first, last in periods if first <= end and last >= start]
            ambiguous = len(matches) > 1
            if len(matches) == 1 and matches[0][1] <= start and end <= matches[0][2]:
                vacation_id = matches[0][0]

        if vacation_id is None:
            counts["ambiguous" if ambiguous else "unmatched"] += 1
            if assignment:
                remove.append(assignment.pk)
        elif assignment is None:
            create.append(TrackVacationAssignment(track=track, vacation_id=vacation_id, automatic=True))
        elif assignment.vacation_id != vacation_id:
            assignment.vacation_id = vacation_id
            assignment.reviewed_at = now
            update.append(assignment)
        else:
            counts["unchanged"] += 1

    if apply:
        TrackVacationAssignment.objects.filter(pk__in=remove, automatic=True).delete()
        TrackVacationAssignment.objects.bulk_create(create)
        TrackVacationAssignment.objects.bulk_update(update, ["vacation", "reviewed_at"])
    return counts | {"created": len(create), "updated": len(update), "removed": len(remove)}
