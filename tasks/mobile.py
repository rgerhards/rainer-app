from django.apps import apps
from django.db import transaction
from django.http import JsonResponse, UnreadablePostError
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from .models import Task
from .services import ACTIONS, ARCHIVE_RETENTION, act, active_notifications, archived_notifications


def _snapshot(owner, *, include_tasks, include_archive=False, applied=None):
    now = timezone.now()
    notes = active_notifications(owner, now=now)
    if include_archive:
        notes = notes | archived_notifications(owner, now=now)
    notifications = list(notes.order_by("at", "id"))
    items = []
    for item in notifications:
        expires = item.expires
        if item.archived_at:
            expires = item.archived_at + ARCHIVE_RETENTION
        entry = {
            "id": item.pk,
            "version": str(item.version),
            "title": item.title,
            "at": int(item.at.timestamp()),
            "expires": int(expires.timestamp()) if expires else None,
            "task": item.task_id is not None,
            "read": item.read_at is not None,
        }
        if item.archived_at:
            entry["archived_at"] = int(item.archived_at.timestamp())
        items.append(entry)
    payload = {"items": items}
    if include_archive:
        payload["archive_supported"] = True
    if include_tasks:
        reminder_ids = {item.task_id: item.pk for item in notifications if item.task_id is not None}
        tasks = Task.objects.filter(owner=owner, completed_at__isnull=True).order_by("pk")
        payload["tasks"] = [
            {
                "id": task.pk,
                "title": task.title,
                "due": task.due.isoformat() if task.due is not None else None,
                "due_time": task.due_time.isoformat(timespec="minutes") if task.due_time is not None else None,
                "revisit": task.revisit.isoformat() if task.revisit is not None else None,
                "revisit_time": (
                    task.revisit_time.isoformat(timespec="minutes") if task.revisit_time is not None else None
                ),
                "reminder_id": reminder_ids.get(task.pk),
            }
            for task in tasks
        ]
    if applied is not None:
        payload["applied"] = applied
    return JsonResponse(payload)


@csrf_exempt
@never_cache
@require_http_methods(["GET", "POST"])
def mobile(request):
    unauthorized = {"error": "unauthorized"}
    if not apps.is_installed("lunch"):
        return JsonResponse(unauthorized, status=401)

    from lunch.mobile import _device, _json, _lock_device_account, _uuid

    device = _device(request)
    if device is None:
        return JsonResponse(unauthorized, status=401)
    if request.method == "POST":
        try:
            data = _json(request, max_bytes=512)
            if data.keys() != {"id", "version", "action"}:
                raise ValueError
            item_id = data["id"]
            action = data["action"]
            version = _uuid(data["version"])
            if type(item_id) is not int or not 1 <= item_id <= 2**63 - 1:
                raise ValueError
            if not isinstance(action, str) or action not in ACTIONS:
                raise ValueError
        except (ValueError, RecursionError, UnreadablePostError):
            return JsonResponse({"error": "invalid_request"}, status=400)

    with transaction.atomic():
        account = _lock_device_account(device)
        if account is None:
            return JsonResponse(unauthorized, status=401)
        owner = account.user
        applied = None
        if request.method == "POST":
            applied = act(owner, item_id, version, action)
        return _snapshot(owner, include_tasks=request.GET.get("tasks") == "1",
                         include_archive=request.GET.get("archive") == "1",
                         applied=applied if request.headers.get("X-Rainer-App-Version") else None)
