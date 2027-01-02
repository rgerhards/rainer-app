"""Confirmed weights only. Camera images never leave the browser or phone."""
import json
import re
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from .google import HealthError
from .models import GoogleHealthConnection
from .weight_capture import capture_weight, get_tare, latest_weight, set_tare


def _access(user):
    connection = GoogleHealthConnection.objects.filter(owner=user).first()
    return {
        "connected": connection is not None,
        "write_authorized": bool(connection and connection.weight_write_authorized),
    }


@sensitive_variables()
def _save(user, data, device=None):
    raw = data.get("kilograms")
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{1,3}(?:[.,][0-9]{1,3})?", raw):
        raise ValidationError("Ungültiges Gewicht.", code="invalid_weight")
    # Use the deduction confirmed on the device, even after an offline settings change.
    tare = data.get("tare_grams", "")
    if not isinstance(tare, str) or not re.fullmatch(r"[0-9]{1,4}", tare):
        raise ValidationError("Ungültiger Abzug in Gramm.", code="invalid_tare")
    kg = Decimal(raw.replace(",", ".")) - Decimal(tare) / 1000
    if kg <= 0:
        raise ValidationError("Ungültiges Gewicht.", code="invalid_weight")
    measured_at = datetime.fromisoformat(data["measured_at"].replace("Z", "+00:00"))
    if timezone.is_naive(measured_at) or not 1900 <= measured_at.year <= 9998:
        raise ValueError
    return capture_weight(user, kilograms=kg, measured_at=timezone.localtime(measured_at),
                          client_id=UUID(data["client_id"]), device=device)


@csrf_exempt
@never_cache
@require_http_methods(["GET", "POST"])
@sensitive_variables()
def mobile_weight(request):
    device = getattr(request, "paired_device", None)
    if device is None:
        return JsonResponse({"error": "unauthorized"}, status=401)
    user = device.account.user
    access = _access(user)
    try:
        if request.method == "GET":
            latest = latest_weight(user)
            return JsonResponse({
                **access, **get_tare(user),
                "kilograms": format(latest.kilograms, ".3f") if latest else None,
                "measured_at": latest.measured_at.isoformat() if latest else None,
            })
        if request.content_type != "application/json" or int(request.META.get("CONTENT_LENGTH") or 0) > 2048:
            raise ValueError
        data = json.loads(request.body)
        if isinstance(data, dict) and set(data) == {"tare_grams", "tare_version"}:
            return JsonResponse(set_tare(user, device=device, **data))
        if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
            raise ValueError
        result = _save(user, data, device)
    except ValidationError as error:
        status = {"conflict": 409, "unauthorized": 401}.get(error.code, 400)
        return JsonResponse({"error": error.code}, status=status)
    except (ValueError, KeyError, OverflowError, RecursionError):
        return JsonResponse({"error": "invalid_reading"}, status=400)
    except HealthError:
        return JsonResponse({"error": "unavailable"}, status=503)
    return JsonResponse({**access, "exported": result.exported})


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
@sensitive_variables()
def capture(request):
    context = {**_access(request.user), **get_tare(request.user), "client_id": uuid4(), "measured_at": timezone.now().isoformat()}
    try:
        context["latest"] = latest_weight(request.user)
        if request.method == "POST":
            if request.POST.get("action") == "tare":
                grams = request.POST.get("tare_grams", "")
                version = request.POST.get("tare_version", "")
                if not re.fullmatch(r"[0-9]{1,4}", grams) or not re.fullmatch(r"[0-9]{1,18}", version):
                    raise ValidationError("Bitte den Abzug in ganzen Gramm zwischen 0 und 9999 eingeben.")
                set_tare(request.user, tare_grams=int(grams), tare_version=int(version))
                messages.success(request, "Persönlicher Gewichtsabzug gespeichert.")
                return redirect("health:capture")
            context.update({key: request.POST.get(key, "") for key in ("kilograms", "client_id", "measured_at")})
            result = _save(request.user, request.POST)
            if request.POST.get("photo_error") == "1":
                messages.warning(request, "Das Waagenfoto konnte nicht mit der Bestätigung abgeglichen werden.")
            if result.exported:
                messages.success(request, "Gewicht gespeichert und an Google Health übertragen.")
            elif context["write_authorized"]:
                messages.info(request, "Gewicht gespeichert. Die Übertragung an Google Health steht noch aus.")
            else:
                messages.success(request, "Gewicht nur in der App gespeichert.")
            return redirect("health:overview")
    except ValidationError as error:
        context["error"] = error.messages[0]
    except (KeyError, ValueError, OverflowError):
        context["error"] = "Die Messung ist ungültig. Bitte öffne die Erfassung erneut."
    except HealthError as error:
        context["error"] = str(error)
    return render(request, "health/capture.html", context)
