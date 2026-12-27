from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Q

from .location_models import VacationLocationShare


ONE_DAY = timedelta(days=1)


def _midnight(day, zone):
    return datetime.combine(day, time.min, tzinfo=zone).astimezone(UTC)


def trip_window(vacation, zone, starts_at, ends_at):
    """Intersect the person's confirmed instants with the current trip dates."""
    if vacation.start_date and starts_at.astimezone(zone).date() < vacation.start_date:
        starts_at = max(starts_at, _midnight(vacation.start_date, zone))
    if vacation.end_date and ends_at.astimezone(zone).date() > vacation.end_date:
        ends_at = min(ends_at, _midnight(vacation.end_date + ONE_DAY, zone))
    return starts_at, ends_at


def confirmed_days(starts_at, ends_at, zone):
    if starts_at >= ends_at:
        return []
    first = starts_at.astimezone(zone).date()
    last = (ends_at.astimezone(UTC) - timedelta(microseconds=1)).astimezone(zone).date()
    days = (date.fromordinal(ordinal) for ordinal in range(first.toordinal(), last.toordinal() + 1))
    return [day for day in days if _midnight(day, zone) < _midnight(day + ONE_DAY, zone)]


def outgoing_location_shares(user):
    return VacationLocationShare.objects.filter(owner=user).defer("segments").select_related(
        "vacation", "recipient",
    ).prefetch_related("days").order_by("vacation_id", "recipient_id")


def revoke_member_location_shares(vacation, user_id, *, using=None):
    VacationLocationShare.objects.using(using).filter(vacation=vacation).filter(
        Q(owner_id=user_id) | Q(recipient_id=user_id),
    ).delete()


def crop_location_shares(vacation, using):
    """Persist a restriction so extending a shortened trip cannot restore access."""
    with transaction.atomic(using=using):
        shares = VacationLocationShare.objects.using(using).select_for_update().filter(
            vacation_id=vacation.pk,
        ).defer("segments")
        for share in shares:
            zone = ZoneInfo(share.time_zone)
            starts_at, ends_at = trip_window(vacation, zone, share.starts_at, share.ends_at)
            if (starts_at, ends_at) == (share.starts_at, share.ends_at):
                continue
            days = confirmed_days(starts_at, ends_at, zone)
            share.days.exclude(day__in=days).delete()
            if not share.days.exists():
                share.delete()
                continue
            share.starts_at, share.ends_at = starts_at, ends_at
            share.version += 1
            share.save(update_fields=["starts_at", "ends_at", "version"])
