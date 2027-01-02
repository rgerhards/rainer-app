import json

from cryptography.fernet import InvalidToken
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_datetime
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST, require_safe
from PIL import Image

from . import photos
from .google import HealthError, data_cipher


@sensitive_variables()
def _upload(request, owner, device=None):
    try:
        if request.content_type != "application/json":
            raise ValueError
        body = request.read(photos.MAX_JSON_BYTES + 1)
        if len(body) > photos.MAX_JSON_BYTES:
            raise ValueError
        capture = photos.decode_photo(json.loads(body))
        photos.store(owner, *capture, device=device)
    except ValidationError as error:
        return JsonResponse({"error": error.code}, status=401 if error.code == "unauthorized" else 409)
    except (ValueError, TypeError, AttributeError, OSError, SyntaxError, RecursionError, Image.DecompressionBombError):
        return JsonResponse({"error": "invalid_photo"}, status=400)
    except HealthError:
        return JsonResponse({"error": "unavailable"}, status=503)
    return JsonResponse({"saved": True})


@login_required
@require_POST
@never_cache
def upload(request):
    return _upload(request, request.user)


@csrf_exempt
@require_POST
@never_cache
def mobile_upload(request):
    device = getattr(request, "paired_device", None)
    if device is None:
        return JsonResponse({"error": "unauthorized"}, status=401)
    return _upload(request, device.account.user, device)


@login_required
@require_safe
@never_cache
def archive(request):
    records = photos.available(request.user).defer("encrypted_photo", "encrypted_crop").order_by("-created_at", "-pk")
    page = Paginator(records, 18).get_page(request.GET.get("seite"))
    rows = []
    try:
        for photo in page:
            details = photo.get_details()
            rows.append((photo, details, parse_datetime(details["measured_at"])))
    except HealthError as error:
        messages.error(request, str(error))
    return render(request, "health/photo_archive.html", {"rows": rows, "page": page})


@login_required
@require_safe
@never_cache
@sensitive_variables()
def image(request, pk):
    photo = get_object_or_404(photos.available(request.user), pk=pk)
    try:
        encrypted = photo.encrypted_crop if request.GET.get("ausschnitt") == "1" else photo.encrypted_photo
        jpeg = data_cipher().decrypt(bytes(encrypted))
    except (HealthError, InvalidToken, TypeError):
        raise Http404 from None
    response = HttpResponse(jpeg, content_type="image/jpeg")
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
@transaction.atomic
def manage(request, pk):
    records = photos.available(request.user).defer("encrypted_payload", "encrypted_photo", "encrypted_crop")
    if request.method != "POST":
        photo = get_object_or_404(records, pk=pk)
        return render(request, "health/photo_delete.html", {"photo": photo})
    photo = get_object_or_404(records.select_for_update(), pk=pk)
    action = request.POST.get("action")
    if action == "delete":
        photo.encrypted_payload = b""
        photo.encrypted_photo = None
        photo.encrypted_crop = None
        photo.pinned = False
        photo.expires_at = None
        photo.save(update_fields=["encrypted_photo", "encrypted_crop", "encrypted_payload", "pinned", "expires_at"])
        messages.success(request, "Waagenfoto gelöscht.")
    elif action in {"pin", "unpin"}:
        photo.pinned = action == "pin"
        photo.save(update_fields=["pinned"])
        messages.success(request, "Waagenfoto angeheftet." if photo.pinned else "Waagenfoto freigegeben.")
    else:
        return HttpResponse(status=400)
    return redirect("health:photo_archive")
