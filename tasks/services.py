from datetime import UTC, datetime, time, timedelta
from uuid import UUID, uuid4

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import Notification, Task


SNOOZE_LABELS = {
    "snooze_15": "15 Minuten",
    "snooze_60": "1 Stunde",
    "snooze_180": "3 Stunden",
    "snooze_tomorrow": "Morgen um 09:00 Uhr",
}
_SNOOZE_MINUTES = {"snooze_15": 15, "snooze_60": 60, "snooze_180": 180}
ARCHIVE_RETENTION = timedelta(days=90)
ACTIONS = {"read", "archive", "done", "tomorrow", *SNOOZE_LABELS}
TASK_FIELDS = ("title", "due", "due_time", "revisit", "revisit_time", "remind_at", "repeat_days")


def active_notifications(owner, *, now=None):
    now = timezone.now() if now is None else now
    return Notification.objects.filter(owner=owner, archived_at__isnull=True).filter(
        Q(expires__isnull=True) | Q(expires__gt=now),
    ).filter(
        Q(task__isnull=True) | Q(task__owner=owner, task__completed_at__isnull=True),
    )


def archived_notifications(owner, *, now=None):
    now = timezone.now() if now is None else now
    return Notification.objects.filter(
        owner=owner, task__isnull=True, archived_at__gt=now - ARCHIVE_RETENTION,
    )


def archive_read(owner):
    now = timezone.now()
    return active_notifications(owner, now=now).filter(
        task__isnull=True, read_at__isnull=False, at__lte=now,
    ).update(archived_at=now)


def notify(owner, title, at=None, source="manual", area="private", expires=None):
    return Notification.objects.create(
        owner=owner, title=title, at=timezone.now() if at is None else at, source=source,
        area=area, expires=expires,
    )


def _lock_task(owner_id, pk):
    return Task.objects.select_for_update().filter(owner_id=owner_id, pk=pk).first()


def _refresh_reminder(task, *, changed):
    if task.remind_at is None or task.completed_at is not None:
        Notification.objects.filter(task=task).delete()
        return
    details = {
        "owner_id": task.owner_id, "title": task.title, "source": "task", "at": task.remind_at,
    }
    if changed:
        Notification.objects.update_or_create(
            task=task, defaults={**details, "read_at": None, "version": uuid4()},
        )
    else:
        Notification.objects.get_or_create(task=task, defaults=details)


@transaction.atomic
def save_task(task):
    if task.pk is None:
        task.save()
        _refresh_reminder(task, changed=True)
        return task
    current = _lock_task(task.owner_id, task.pk)
    if current is None:
        return None
    task.completed_at = current.completed_at
    if current.completed_at is not None:
        return current
    changed = any(getattr(current, field) != getattr(task, field) for field in TASK_FIELDS)
    if changed:
        task.save(update_fields=TASK_FIELDS)
    _refresh_reminder(task, changed=changed)
    return task


def _next_task(task, today):
    try:
        reminder = timezone.localtime(task.remind_at) if task.remind_at is not None else None
        anchor = task.due or task.revisit or (reminder.date() if reminder is not None else today)
        # Preserve the spacing between fields when a late completion moves the next occurrence.
        delta = timedelta(days=task.repeat_days) + max(today - anchor, timedelta())
        revisit = task.revisit + delta if task.revisit is not None else None
        if task.due is None and revisit is None and reminder is None:
            revisit = today + delta
        return Task(
            owner_id=task.owner_id,
            title=task.title,
            due=task.due + delta if task.due is not None else None,
            due_time=task.due_time,
            revisit=revisit,
            revisit_time=task.revisit_time,
            remind_at=reminder + delta if reminder is not None else None,
            repeat_days=task.repeat_days,
        )
    except OverflowError:
        # A date past the storage range cannot be scheduled.
        return None


def _complete_locked(task):
    now = timezone.now()
    task.completed_at = now
    task.save(update_fields=["completed_at"])
    _refresh_reminder(task, changed=True)
    if task.repeat_days:
        next_task = _next_task(task, timezone.localdate(now))
        if next_task is not None:
            save_task(next_task)
    return task


@transaction.atomic
def complete(task):
    current = _lock_task(task.owner_id, task.pk)
    if current is not None and current.completed_at is None:
        return _complete_locked(current)
    return None


def _tomorrow_locked(task):
    task.revisit = timezone.localdate() + timedelta(days=1)
    task.revisit_time = None
    local_time = time(9) if task.remind_at is None else timezone.localtime(task.remind_at).time()
    task.remind_at = timezone.make_aware(datetime.combine(task.revisit, local_time))
    task.save(update_fields=["revisit", "revisit_time", "remind_at"])
    _refresh_reminder(task, changed=True)
    return task


@transaction.atomic
def tomorrow(task):
    current = _lock_task(task.owner_id, task.pk)
    if current is not None and current.completed_at is None:
        return _tomorrow_locked(current)
    return None


def _snooze_locked(task, action, *, now):
    local_timezone = timezone.get_default_timezone()
    if action == "snooze_tomorrow":
        tomorrow_date = timezone.localdate(now, local_timezone) + timedelta(days=1)
        remind_at = datetime.combine(tomorrow_date, time(9), tzinfo=local_timezone)
    else:
        minute = now.astimezone(UTC).replace(second=0, microsecond=0)
        remind_at = (minute + timedelta(minutes=_SNOOZE_MINUTES[action])).astimezone(local_timezone)
    task.revisit = remind_at.date()
    task.revisit_time = remind_at.time()
    task.remind_at = remind_at
    task.save(update_fields=["revisit", "revisit_time", "remind_at"])
    _refresh_reminder(task, changed=True)
    return task


@transaction.atomic
def snooze(task, action):
    if action not in SNOOZE_LABELS:
        raise ValueError("Invalid snooze action")
    current = _lock_task(task.owner_id, task.pk)
    if current is not None and current.completed_at is None:
        return _snooze_locked(current, action, now=timezone.now())
    return None


@transaction.atomic
def act(owner, id, version, action):
    if action not in ACTIONS:
        raise ValueError("Invalid notification action")
    try:
        version = version if isinstance(version, UUID) else UUID(version)
    except (AttributeError, TypeError, ValueError):
        return False
    # Every linked action acquires the task lock before the reminder lock.
    candidates = Notification.objects.filter(owner=owner, pk=id, version=version, archived_at__isnull=True)
    candidate = candidates.values("task_id").first()
    if candidate is None:
        return False
    task_id = candidate["task_id"]
    task = None
    if task_id is not None:
        task = _lock_task(owner.pk, task_id)
        if task is None or task.completed_at is not None:
            return False
    now = timezone.now()
    notification = candidates.filter(
        Q(expires__isnull=True) | Q(expires__gt=now),
    ).select_for_update().first()
    if notification is None:
        return False
    if action == "archive":
        if task is not None or notification.at > now:
            return False
        notification.archived_at = now
        notification.read_at = notification.read_at or now
        notification.save(update_fields=["archived_at", "read_at"])
        return True
    if action == "read":
        if notification.read_at is None:
            notification.read_at = now
            notification.save(update_fields=["read_at"])
        return True
    if task is None:
        return False
    if action == "done":
        _complete_locked(task)
    elif action == "tomorrow":
        _tomorrow_locked(task)
    else:
        _snooze_locked(task, action, now=now)
    return True
