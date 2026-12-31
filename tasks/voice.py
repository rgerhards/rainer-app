"""Forward authenticated speech requests to rg-ws for review before saving."""
import json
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
def interpret(data, kind, recorded_on=None, *, transcribe_only=False):
    from .voice_dates import draft
    context = ssl.create_default_context(cafile=str(Path(__file__).with_name("voice.pem")))
    connection = HTTPSConnection("172.19.2.4", 18473, timeout=40, context=context)
    try:
        method, path = ("PUT", "/transcribe") if transcribe_only else ("POST", "/")
        connection.request(method, path, data, {"Content-Type": kind})
        response = connection.getresponse()
        if response.status == 422:
            return JsonResponse({"error": "Keine kurze Sprachaufnahme erkannt. Bitte erneut versuchen."}, status=422)
        if response.status != 200:
            raise ValueError
        result = json.loads(response.read(16384))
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
        result["draft"] = draft(result["text"], task["titel"], recorded_on or now.date(), now=now)
        return JsonResponse(result)
    finally:
        connection.close()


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
        return interpret(data, kind, recorded_on=recorded_on, transcribe_only=mode == "transcribe")
    except (OSError, HTTPException, ValueError):
        return JsonResponse({"error": "Sprachauswertung gerade nicht verfügbar. Bitte später erneut versuchen."}, status=503)
