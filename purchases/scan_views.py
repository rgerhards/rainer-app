from io import BytesIO
from uuid import uuid4

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from .models import ReceiptScan, ReceiptScanPage
from .scan_inbox import (
    MAX_SCAN_PAGES,
    MAX_UPLOAD_PAGE_BYTES,
    MAX_UPLOAD_SCAN_BYTES,
    discard_scan,
    display_jpeg,
    prepare_scan_upload,
    store_scan,
)


class ScanUploadForm(forms.Form):
    capture_id = forms.UUIDField(widget=forms.HiddenInput)


def _visible_scans(owner):
    return ReceiptScan.objects.filter(owner=owner).exclude(status=ReceiptScan.Status.DISCARDED)


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def inbox(request):
    form = ScanUploadForm(request.POST if request.method == "POST" else None, initial={"capture_id": uuid4()})
    if request.method == "POST" and form.is_valid():
        try:
            pages = prepare_scan_upload(request.FILES.getlist("seiten"))
            scan, created = store_scan(request.user.pk, form.cleaned_data["capture_id"], pages)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            if scan.status == ReceiptScan.Status.DISCARDED:
                messages.info(request, "Diese Aufnahme wurde bereits verworfen.")
                return redirect("purchases:scan_inbox")
            if created:
                messages.success(request, "Beleg im Eingang gespeichert.")
            else:
                messages.info(request, "Diese Belegfotos sind im Eingang bereits vorhanden.")
            return redirect("purchases:scan_detail", pk=scan.pk)

    scans = _visible_scans(request.user).order_by("-pk")
    scan_page = Paginator(scans, 30).get_page(request.GET.get("seite"))
    return render(request, "purchases/scan_inbox.html", {
        "form": form,
        "scan_page": scan_page,
        "max_pages": MAX_SCAN_PAGES,
        "max_page_mib": MAX_UPLOAD_PAGE_BYTES // (1024 * 1024),
        "max_scan_mib": MAX_UPLOAD_SCAN_BYTES // (1024 * 1024),
    })


@login_required
@require_safe
@never_cache
def detail(request, pk):
    scan = get_object_or_404(_visible_scans(request.user).select_related("receipt").defer(
        "receipt__pdf", "receipt__original_text",
    ), pk=pk)
    receipt = scan.receipt if scan.receipt_id and scan.receipt.owner_id == request.user.pk else None
    return render(request, "purchases/scan_detail.html", {
        "scan": scan,
        "receipt": receipt,
        "pages": scan.pages.values("position", "width", "height"),
        "can_discard": scan.status == ReceiptScan.Status.PENDING,
    })


@login_required
@require_safe
@never_cache
def page_image(request, pk, position):
    page = get_object_or_404(
        ReceiptScanPage.objects.filter(scan__in=_visible_scans(request.user)),
        scan_id=pk, position=position,
    )
    return FileResponse(
        BytesIO(display_jpeg(page.image)), content_type="image/jpeg", filename=f"beleg-seite-{position}.jpg",
    )


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def discard(request, pk):
    scan = get_object_or_404(_visible_scans(request.user), pk=pk, status=ReceiptScan.Status.PENDING)
    if request.method == "POST":
        if discard_scan(request.user.pk, scan.pk):
            messages.success(request, "Beleg verworfen und Fotos gelöscht.")
        else:
            messages.info(request, "Der Beleg konnte nicht mehr verworfen werden.")
        return redirect("purchases:scan_inbox")
    return render(request, "purchases/scan_discard.html", {"scan": scan})
