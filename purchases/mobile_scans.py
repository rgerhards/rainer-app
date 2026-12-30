"""Receipt inbox access for paired Android devices."""

import base64
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.http import HttpResponse, JsonResponse, UnreadablePostError
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_safe

from lunch.mobile import _device, _error, _json, _lock_device_account

from .models import ReceiptScan, ReceiptScanPage
from .scan_inbox import MAX_MOBILE_PAGE_BYTES, MAX_SCAN_PAGES, display_jpeg, prepare_mobile_scan, store_scan


MAX_ENCODED_PAGE_BYTES = 4 * ((MAX_MOBILE_PAGE_BYTES + 2) // 3)
MAX_JSON_BYTES = MAX_SCAN_PAGES * MAX_ENCODED_PAGE_BYTES + 1024
LIST_LIMIT = 50


def _serialize(scan):
    return {
        "id": scan.pk,
        "capture_id": str(scan.capture_id),
        "status": scan.status,
        "page_count": scan.page_count,
        "created_at": scan.created_at.isoformat(),
    }


def _body(request):
    data = _json(request, max_bytes=MAX_JSON_BYTES)
    raw_id = data.get("capture_id")
    if not isinstance(raw_id, str) or len(raw_id) != 36:
        raise ValueError
    capture_id = UUID(raw_id)
    if str(capture_id) != raw_id.lower() or set(data) != {"capture_id", "pages"}:
        raise ValueError
    pages = data["pages"]
    if not isinstance(pages, list) or not 1 <= len(pages) <= MAX_SCAN_PAGES:
        raise ValidationError("Ungültige Seitenanzahl", code="invalid_page_count")
    if any(not isinstance(page, str) or not page for page in pages):
        raise ValueError
    if any(len(page) > MAX_ENCODED_PAGE_BYTES for page in pages):
        raise ValidationError("Belegseite zu groß", code="page_too_large")
    return capture_id, [base64.b64decode(page, validate=True) for page in pages]


def _list_scans(request, owner_id):
    scans = ReceiptScan.objects.filter(owner_id=owner_id).exclude(status=ReceiptScan.Status.DISCARDED)
    before = request.GET.get("before")
    if before is not None:
        if not (1 <= len(before) <= 19 and before.isascii() and before.isdecimal()):
            return _error("invalid_cursor", 400)
        scans = scans.filter(pk__lt=int(before))
    rows = list(scans.order_by("-pk")[:LIST_LIMIT + 1])
    return JsonResponse({
        "scans": [_serialize(scan) for scan in rows[:LIST_LIMIT]],
        "next_before": rows[LIST_LIMIT - 1].pk if len(rows) > LIST_LIMIT else None,
    })


@csrf_exempt
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def collection(request):
    try:
        device = _device(request)
        if device is None:
            return _error("unauthorized", 401)
        if request.method != "POST":
            return _list_scans(request, device.account.user_id)

        capture_id, raw_pages = _body(request)
        prepared = prepare_mobile_scan(raw_pages)
        with transaction.atomic():
            account = _lock_device_account(device)
            if account is None:
                return _error("unauthorized", 401)
            scan, _ = store_scan(account.user_id, capture_id, prepared)
        # A paired device clears the local upload only when its UUID is acknowledged.
        return JsonResponse({**_serialize(scan), "capture_id": str(capture_id)})
    except ValidationError as error:
        status = 409 if error.code == "capture_conflict" else 400
        return _error(error.code or "invalid_scan", status)
    except (ValueError, RecursionError, UnreadablePostError):
        return _error("invalid_scan", 400)
    except DatabaseError:
        return _error("mobile_unavailable", 503)


@never_cache
@require_safe
def page(request, pk, position):
    try:
        device = _device(request)
        if device is None:
            return _error("unauthorized", 401)
        image = ReceiptScanPage.objects.filter(
            scan_id=pk, scan__owner_id=device.account.user_id, position=position,
        ).exclude(scan__status=ReceiptScan.Status.DISCARDED).values_list("image", flat=True).first()
    except DatabaseError:
        return _error("mobile_unavailable", 503)
    if image is None:
        return _error("page_not_found", 404)
    return HttpResponse(display_jpeg(image), content_type="image/jpeg")
