from django.db.models import Q
from django.utils import timezone

from vacations.models import Vacation


def available_vacations(owner):
    return Vacation.objects.filter(
        source__owner=owner, status__in=[Vacation.Status.CONFIRMED, Vacation.Status.PENDING],
    )


def vacation_suggestions(vacations, track_start, track_end):
    if not track_start:
        return vacations.none()
    start = timezone.localdate(track_start)
    end = max(start, timezone.localdate(track_end)) if track_end else start
    return vacations.filter(start_date__lte=end).filter(
        Q(end_date__gte=start) | Q(end_date__isnull=True, start_date__gte=start),
    )
