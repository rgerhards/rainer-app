"""Paired-device endpoints for task speech capture and reviewed task creation."""
import json
import re
from datetime import UTC, datetime
from http.client import HTTPException
from zoneinfo import ZoneInfo

from django.apps import apps
from django.db import IntegrityError, transaction
from django.http import JsonResponse, UnreadablePostError
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_POST

from core.modules import module_active

from .forms import WebTaskForm
from .services import save_task

MAX_AUDIO_BYTES = 2 * 1024 * 1024
BERLIN = ZoneInfo("Europe/Berlin")
VOICE_FIELDS = {"id", "title", "due", "due_time", "remind_at", "reminder_mode"}


def _device_owner(request):
    if not apps.is_installed("lunch"):
        return None, None, JsonResponse({"error": "Dieses Gerät ist nicht berechtigt."}, status=401)
    from lunch.mobile import _device, _lock_device_account

    device = _device(request)
    if device is None:
        return None, None, JsonResponse({"error": "Dieses Gerät ist nicht berechtigt."}, status=401)
    device.required_module = "tasks"
    with transaction.atomic():
        account = _lock_device_account(device)
        if account is None:
            return None, None, JsonResponse({"error": "Dieses Gerät ist nicht mehr gekoppelt."}, status=401)
        if not module_active(account.user, "tasks"):
            return None, None, JsonResponse({"error": "Das Aufgabenmodul ist für dieses Gerät deaktiviert."}, status=403)
        return device, account.user, None


def _recorded_day(value):
    if not isinstance(value, str) or re.fullmatch(r"[0-9]{1,16}", value) is None:
        raise ValueError
    moment = datetime.fromtimestamp(int(value) / 1000, tz=UTC)
    return moment.astimezone(BERLIN).date()


@csrf_exempt
@never_cache
@require_POST
@sensitive_post_parameters()
@sensitive_variables()
def voice_mobile(request):
    _, _, denied = _device_owner(request)
    if denied is not None:
        return denied
    if request.content_type not in {"application/octet-stream", "audio/mp4"}:
        return JsonResponse({"error": "Die Audioaufnahme hat ein ungültiges Format."}, status=400)
    try:
        recorded_on = _recorded_day(request.headers.get("X-Recorded-At"))
        data = request.read(MAX_AUDIO_BYTES + 1)
        if not data or len(data) > MAX_AUDIO_BYTES:
            raise ValueError
    except (ValueError, OverflowError, OSError, UnreadablePostError):
        return JsonResponse({"error": "Die Aufnahme muss eine gültige Zeitangabe haben und darf höchstens 2 MB groß sein."}, status=400)

    from . import voice

    try:
        return voice.interpret(data, "application/octet-stream", recorded_on=recorded_on)
    except (OSError, HTTPException, ValueError):
        return JsonResponse({"error": "Die Sprachauswertung ist gerade nicht verfügbar."}, status=503)


def _bad_save(message="Die Aufgabendaten sind ungültig."):
    return JsonResponse({"error": message}, status=400)


@csrf_exempt
@never_cache
@require_POST
@sensitive_post_parameters()
@sensitive_variables()
def voice_mobile_save(request):
    device, _, denied = _device_owner(request)
    if denied is not None:
        return denied
    try:
        if request.content_type != "application/json":
            raise ValueError
        raw = request.read(8193)
        if len(raw) > 8192:
            raise ValueError
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict) or payload.keys() != VOICE_FIELDS:
            raise ValueError
        from lunch.mobile import _uuid

        request_id = _uuid(payload["id"])
        if not all(isinstance(payload[key], str) for key in VOICE_FIELDS - {"id"}):
            raise ValueError
        if payload["reminder_mode"] not in {"custom", "off", "due"}:
            raise ValueError
    except (ValueError, TypeError, UnicodeDecodeError, RecursionError, UnreadablePostError):
        return _bad_save("Die Anfrage enthält ungültige oder fehlende Angaben.")

    form_data = {
        "title": payload["title"],
        "due": payload["due"],
        "due_time": payload["due_time"],
        "remind_at": payload["remind_at"],
        "reminder_mode": payload["reminder_mode"],
        "repeat_days": "0",
    }
    form = WebTaskForm(form_data)
    if not form.is_valid():
        message = next(iter(form.errors.values()))[0] if form.errors else "Die Aufgabendaten sind ungültig."
        return _bad_save(str(message))

    from .models import VoiceReceipt

    try:
        with transaction.atomic():
            from lunch.mobile import _lock_device_account

            account = _lock_device_account(device)
            if account is None:
                return JsonResponse({"error": "Dieses Gerät ist nicht mehr gekoppelt."}, status=401)
            if not module_active(account.user, "tasks"):
                return JsonResponse({"error": "Das Aufgabenmodul ist für dieses Gerät deaktiviert."}, status=403)
            owner = account.user
            if VoiceReceipt.objects.filter(owner=owner, request_id=request_id).exists():
                return JsonResponse({"ok": True})
            task = form.save(commit=False)
            task.owner = owner
            save_task(task)
            VoiceReceipt.objects.create(owner=owner, request_id=request_id)
    except IntegrityError:
        if VoiceReceipt.objects.filter(owner=owner, request_id=request_id).exists():
            return JsonResponse({"ok": True})
        raise
    return JsonResponse({"ok": True})
