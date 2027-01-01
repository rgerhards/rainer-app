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
from .weight_capture import capture_weight, latest_weight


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
    kg = Decimal(raw.replace(",", "."))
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
                **access,
                "kilograms": format(latest.kilograms, ".3f") if latest else None,
                "measured_at": latest.measured_at.isoformat() if latest else None,
            })
        if request.content_type != "application/json" or int(request.META.get("CONTENT_LENGTH") or 0) > 2048:
            raise ValueError
        data = json.loads(request.body)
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
    context = {**_access(request.user), "client_id": uuid4(), "measured_at": timezone.now().isoformat()}
    try:
        context["latest"] = latest_weight(request.user)
        if request.method == "POST":
            context.update({key: request.POST.get(key, "") for key in ("kilograms", "client_id", "measured_at")})
            result = _save(request.user, request.POST)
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
