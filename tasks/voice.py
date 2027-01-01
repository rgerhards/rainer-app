"""Forward authenticated speech requests to rg-ws for review before saving."""
import json
import os
import ssl
from datetime import date
from http.client import HTTPException, HTTPSConnection
from pathlib import Path

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods


@sensitive_variables()
def interpret(data, kind, recorded_on=None, *, transcribe_only=False, consent=None, source="web"):
    from .voice_dates import draft
    context = ssl.create_default_context(cafile=str(Path(__file__).with_name("voice.pem")))
    connection = HTTPSConnection("172.19.2.4", 18473, timeout=40, context=context)
    try:
        method, path = ("PUT", "/transcribe") if transcribe_only else ("POST", "/")
        headers = {"Content-Type": kind}
        if consent is not None and not transcribe_only:
            path = "/diagnostic"
            headers["Authorization"] = "Bearer " + os.environ["VOICE_DIAGNOSTIC_TOKEN"]
        connection.request(method, path, data, headers)
        response = connection.getresponse()
        if response.status == 422:
            if consent is not None:
                try:
                    error = json.loads(response.read(65536))
                except ValueError:
                    error = None
                if isinstance(error, dict):
                    _save_trace(consent, source, error.get("_trace"), None, recorded_on)
            return JsonResponse({"error": "Keine kurze Sprachaufnahme erkannt. Bitte erneut versuchen."}, status=422)
        if response.status != 200:
            raise ValueError
        result = json.loads(response.read(65536 if consent is not None else 16384))
        if not isinstance(result, dict) or not isinstance(result.get("text"), str):
            raise ValueError
        if transcribe_only:
            if not 0 < len(result["text"].strip()) <= 500:
                raise ValueError
            return JsonResponse({"text": result["text"], "asr_ms": result.get("asr_ms")})
        task = result.get("task")
        if not isinstance(task, dict) or not isinstance(task.get("titel"), str):
            raise ValueError
        now = timezone.localtime()
        suggestion = task.pop("zeitplan", None)
        result["draft"] = draft(result["text"], task["titel"], recorded_on or now.date(),
                                now=now, suggestion=suggestion, fragment=task.get("erinnerung"))
        trace = result.pop("_trace", None)
        if consent is not None:
            _save_trace(consent, source, trace, result["draft"], recorded_on or now.date())
        return JsonResponse(result)
    finally:
        connection.close()


@sensitive_variables()
def _save_trace(consent, source, trace, proposal, recorded_on):
    from django.db import DatabaseError
    from .voice_debug import record
    if isinstance(trace, dict) and "request" in trace and "response" in trace:
        try:
            record(consent, source, trace, proposal, recorded_on)
        except DatabaseError:
            # A diagnostic write must not prevent review of a valid task.
            pass


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
@sensitive_variables()
def voice(request):
    if request.method == "GET":
        from .forms import WebTaskForm
        return render(request, "tasks/voice.html", {"form": WebTaskForm(), "today": timezone.localdate()})
    try:
        recorded_on = date.fromisoformat(request.POST.get("recorded_on", timezone.localdate().isoformat()))
        if recorded_on > timezone.localdate():
            raise ValueError
    except ValueError:
        return JsonResponse({"error": "Bitte den Aufnahmetag prüfen."}, status=400)
    audio = request.FILES.get("audio")
    text = request.POST.get("text", "").strip()
    mode = request.POST.get("mode", "")
    if mode not in {"", "transcribe"} or (mode == "transcribe" and not audio):
        return JsonResponse({"error": "Zum Diktieren eine Aufnahme wählen."}, status=400)
    if audio and not text and audio.size <= 2 * 1024 * 1024:
        data, kind = audio.read(), "application/octet-stream"
    elif audio is None and 0 < len(text) <= 500:
        data, kind = text.encode(), "text/plain"
    else:
        return JsonResponse({"error": "Eine Aufnahme bis 2 MB oder einen Text bis 500 Zeichen wählen."}, status=400)
    try:
        from .voice_debug import active_consent
        consent = None if mode == "transcribe" else active_consent(request.user)
        return interpret(data, kind, recorded_on=recorded_on, transcribe_only=mode == "transcribe",
                         consent=consent)
    except (OSError, HTTPException, ValueError):
        return JsonResponse({"error": "Sprachauswertung gerade nicht verfügbar. Bitte später erneut versuchen."}, status=503)
