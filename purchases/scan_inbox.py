"""Validate paper receipt images before storing an owner-private scan."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from struct import error as StructError

from django.core.exceptions import ValidationError
from django.db import transaction
from PIL import Image, ImageOps

from .models import ReceiptScan, ReceiptScanPage


MAX_SCAN_PAGES = 6
MAX_UPLOAD_PAGE_BYTES = 5 * 1024 * 1024
MAX_UPLOAD_SCAN_BYTES = 12 * 1024 * 1024
MAX_MOBILE_PAGE_BYTES = 1024 * 1024
MAX_INPUT_PIXELS = 20_000_000
MAX_INPUT_EDGE = 12_000
MAX_STORED_EDGE = 2800
MAX_STORED_PAGE_BYTES = 640 * 1024


@dataclass(frozen=True)
class PreparedPage:
    image: bytes
    width: int
    height: int
    source_digest: bytes


def _validate_count(count):
    if not 1 <= count <= MAX_SCAN_PAGES:
        raise ValidationError(f"Bitte wähle ein bis {MAX_SCAN_PAGES} Belegseiten aus.", code="invalid_page_count")


def _page_size_error():
    return ValidationError("Eine Belegseite ist zu groß.", code="page_too_large")


def _optimize_page(raw, formats):
    try:
        with Image.open(BytesIO(raw), formats=formats) as source:
            width, height = source.size
            if max(width, height) > MAX_INPUT_EDGE or width * height > MAX_INPUT_PIXELS:
                raise _page_size_error()
            if getattr(source, "n_frames", 1) != 1:
                raise ValueError
            # JPEG can scale during decoding. Apply EXIF orientation before the final resize.
            source.draft("L", (MAX_STORED_EDGE, MAX_STORED_EDGE))
            image = ImageOps.exif_transpose(source)
            image.thumbnail((MAX_STORED_EDGE, MAX_STORED_EDGE), Image.Resampling.LANCZOS)
            if image.has_transparency_data:
                alpha = image.convert("RGBA")
                gray = Image.new("L", image.size, 255)
                gray.paste(alpha.convert("L"), mask=alpha.getchannel("A"))
            else:
                gray = image.convert("L")
    except Image.DecompressionBombError as error:
        raise _page_size_error() from error
    except (OSError, ValueError, SyntaxError, OverflowError, TypeError, StructError) as error:
        expected = "JPEG" if formats == ("JPEG",) else "JPEG oder PNG"
        raise ValidationError(f"Eine Belegseite ist kein lesbares Bild ({expected}).", code="invalid_image") from error

    for quality in (84, 76, 68):
        output = BytesIO()
        gray.save(output, "JPEG", quality=quality, optimize=True)
        if output.tell() <= MAX_STORED_PAGE_BYTES:
            return PreparedPage(output.getvalue(), gray.width, gray.height, sha256(raw).digest())
    raise _page_size_error()


def prepare_scan_upload(files):
    """Prepare Django uploaded files, keeping the order selected in the form."""
    _validate_count(len(files))
    if sum(source.size for source in files) > MAX_UPLOAD_SCAN_BYTES:
        raise ValidationError("Die Belegseiten sind zusammen zu groß.", code="scan_too_large")
    total = 0
    prepared = []
    for source in files:
        raw = source.read(MAX_UPLOAD_PAGE_BYTES + 1)
        if len(raw) > MAX_UPLOAD_PAGE_BYTES:
            raise _page_size_error()
        total += len(raw)
        if total > MAX_UPLOAD_SCAN_BYTES:
            raise ValidationError("Die Belegseiten sind zusammen zu groß.", code="scan_too_large")
        prepared.append(_optimize_page(raw, ("JPEG", "PNG")))
    return prepared


def prepare_mobile_scan(pages):
    _validate_count(len(pages))
    if any(len(page) > MAX_MOBILE_PAGE_BYTES for page in pages):
        raise _page_size_error()
    return [_optimize_page(page, ("JPEG",)) for page in pages]


@transaction.atomic
def store_scan(owner_id, capture_id, prepared):
    """Save all pages together. The original byte sequence identifies an exact retry."""
    _validate_count(len(prepared))
    payload_digest = sha256(b"".join(page.source_digest for page in prepared)).hexdigest()
    scan, created = ReceiptScan.objects.get_or_create(
        owner_id=owner_id, capture_id=capture_id,
        defaults={"payload_digest": payload_digest, "page_count": len(prepared)},
    )
    if not created:
        if scan.payload_digest != payload_digest:
            raise ValidationError("Für diese Aufnahme gibt es bereits andere Belegseiten.", code="capture_conflict")
        return scan, False
    ReceiptScanPage.objects.bulk_create([
        ReceiptScanPage(scan=scan, position=position, image=page.image, width=page.width, height=page.height)
        for position, page in enumerate(prepared, 1)
    ])
    return scan, True


@transaction.atomic
def discard_scan(owner_id, scan_id):
    """Erase pending image data and remember its UUID so uploads cannot resurrect it."""
    scan = ReceiptScan.objects.select_for_update().filter(owner_id=owner_id, pk=scan_id).first()
    if scan is None or scan.status != ReceiptScan.Status.PENDING:
        return False
    scan.pages.all().delete()
    scan.status = ReceiptScan.Status.DISCARDED
    scan.save(update_fields=["status"])
    return True
