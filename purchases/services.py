import re
import unicodedata
from collections import defaultdict, deque
from dataclasses import asdict
from decimal import Decimal
from hashlib import sha256

from core.modules import module_active
from django.contrib.auth import get_user_model
from django.db import transaction

from .models import AmbiguousGmailSource, Product, ProductAlias, Receipt, ReceiptLine, ReceiptScan, Restaurant
from .parser import (
    MAX_PDF_BYTES,
    MAX_TEXT_BYTES,
    PACK_UNITS,
    PARSER_VERSION,
    ParsedReceipt,
    PdfExtractionError,
    edeka_footer_time,
    extract_pdf_text,
    parse_netto,
    parse_receipt,
)


class ReceiptInputError(ValueError):
    pass


AMBIGUOUS_GMAIL_SOURCE = "Die Gmail-Nachricht enthält mehrere gleichnamige Anhänge. Die MIME-Teilkennung fehlt."
DIFFERENT_ORIGINAL = "Für diese Quelle wurde bereits ein anderes Original gespeichert."


def _lock_owner(owner_id):
    get_user_model().objects.select_for_update().only("pk").get(pk=owner_id)


def _normalize_label(label):
    return " ".join(unicodedata.normalize("NFC", label).casefold().split())


def _identity_label(label):
    return _normalize_label(label)[:255]


def _product_for(receipt, line):
    key = _identity_label(line.description)
    if not key:
        return None
    alias = ProductAlias.objects.filter(
        owner_id=receipt.owner_id, merchant=receipt.merchant, description=key,
        quantity_unit=line.quantity_unit, product__owner_id=receipt.owner_id,
    ).first()
    if alias:
        return alias.product_id
    product = Product.objects.create(owner_id=receipt.owner_id, name=line.description)
    ProductAlias.objects.create(
        owner_id=receipt.owner_id, merchant=receipt.merchant, description=key,
        quantity_unit=line.quantity_unit, product=product,
    )
    return product.pk


def _manual_mappings(receipt):
    mappings = defaultdict(deque)
    for line in receipt.lines.all():
        if line.kind == ReceiptLine.Kind.PRODUCT:
            key = (_normalize_label(line.description), line.quantity_unit)
            mappings[key].append(line if line.manual_assignment else None)
    return mappings


def _reparse_lines_by_source(receipt, parsed):
    """Validate that reparse can replace stored rows without dropping edits.

    Source spans identify the receipt row independently of its description, so
    repeated product names cannot accidentally inherit another row's mapping.
    If the parser no longer produces an unambiguous equivalent row, fail before
    changing the receipt or deleting any existing lines.
    """
    def key(line):
        return (line.source_start, line.source_end, line.source_text)

    incoming = defaultdict(list)
    for line in parsed.lines:
        incoming[key(line)].append(line)

    existing = list(receipt.lines.all())
    if any(len(matches) != 1 for matches in incoming.values()):
        raise ReceiptInputError(
            "Die Positionen weichen von der Neuauswertung ab. "
            "Die gespeicherten Daten bleiben erhalten."
        )
    existing_keys = [key(line) for line in existing]
    if len(set(existing_keys)) != len(existing_keys):
        raise ReceiptInputError(
            "Die gespeicherten Positionen enthalten doppelte Quellenangaben. "
            "Die gespeicherten Daten bleiben erhalten."
        )

    preserved = {}
    comparable_fields = (
        "kind", "description", "amount", "quantity", "quantity_unit",
        "unit_price", "discounted", "discount_amount",
    )
    for previous in existing:
        matches = incoming.get(key(previous), [])
        if len(matches) != 1:
            raise ReceiptInputError(
                "Eine gespeicherte Position weicht von der Neuauswertung ab. "
                "Die gespeicherten Daten bleiben erhalten."
            )
        replacement = matches[0]
        if any(getattr(previous, field) != getattr(replacement, field) for field in comparable_fields):
            raise ReceiptInputError(
                "Eine gespeicherte Position weicht von der Neuauswertung ab. "
                "Die gespeicherten Daten bleiben erhalten."
            )
        if previous.manual_assignment:
            if previous.kind != ReceiptLine.Kind.PRODUCT or replacement.kind != ReceiptLine.Kind.PRODUCT:
                raise ReceiptInputError(
                    "Eine manuelle Produktzuordnung passt nicht mehr zu einer Warenposition. "
                    "Die gespeicherten Daten bleiben erhalten."
                )
        preserved[key(previous)] = previous
    return preserved


def _identify_duplicate(receipt, parsed):
    if not parsed.merchant or not parsed.receipt_number or parsed.purchase_date is None:
        return False
    ambiguous_ids = AmbiguousGmailSource.objects.filter(owner_id=receipt.owner_id).values("source_id")
    similar = Receipt.objects.filter(
        owner_id=receipt.owner_id,
        purchase_date=parsed.purchase_date,
        receipt_number=parsed.receipt_number,
        merchant=parsed.merchant,
    ).exclude(pk=receipt.pk).exclude(has_pdf=False, assisted_source_id__in=ambiguous_ids)
    return similar.filter(status=Receipt.Status.CONFIRMED).exists() or similar.filter(pk__lt=receipt.pk).exists()


def _same_transcription(receipt, parsed):
    return (
        receipt.parse_source == Receipt.ParseSource.SCAN
        and bool(parsed.merchant and parsed.branch and parsed.purchase_date and receipt.assisted_text_hash)
        and Receipt.objects.filter(
            owner_id=receipt.owner_id,
            merchant=parsed.merchant,
            assisted_text_hash=receipt.assisted_text_hash,
            status=Receipt.Status.CONFIRMED,
        ).exclude(pk=receipt.pk).exists()
    )


def _find_inbox_duplicate(owner, parsed):
    if parsed.review_reasons or not (parsed.merchant and parsed.branch and parsed.purchase_date):
        return None
    candidates = Receipt.objects.filter(
        owner=owner, status=Receipt.Status.CONFIRMED, merchant=parsed.merchant,
        purchase_date=parsed.purchase_date,
    ).defer("pdf").order_by("pk")
    branch = _normalize_label(parsed.branch)
    if parsed.merchant == Receipt.Merchant.EDEKA:
        # Older EDEKA imports only stored the date, and a manually entered number
        # cannot establish the identity of this layout.
        printed_time = parsed.receipt_time or edeka_footer_time(parsed.original_text, parsed.purchase_date)
        if printed_time is None or parsed.total is None or not parsed.lines:
            return None
        amounts = [line.amount for line in parsed.lines]
        for candidate in candidates.filter(total=parsed.total):
            if _normalize_label(candidate.branch) != branch:
                continue
            candidate_time = candidate.receipt_time or edeka_footer_time(
                candidate.original_text, candidate.purchase_date,
            )
            if candidate_time == printed_time and list(candidate.lines.values_list("amount", flat=True)) == amounts:
                return candidate
    elif "/" in parsed.receipt_number:
        # In these layouts the parser records the register and receipt number together.
        for candidate in candidates.defer("original_text").filter(receipt_number=parsed.receipt_number):
            if _normalize_label(candidate.branch) == branch:
                return candidate
    return None


def _store_parse(receipt, parsed, *, reparse=False):
    reasons = list(dict.fromkeys(parsed.review_reasons))
    if not receipt.has_pdf and AmbiguousGmailSource.objects.filter(
        owner_id=receipt.owner_id, source_id=receipt.assisted_source_id,
    ).exists():
        reasons.append(AMBIGUOUS_GMAIL_SOURCE)
    if _identify_duplicate(receipt, parsed):
        merchant_label = Receipt.Merchant(parsed.merchant).label
        reasons.append(f"Ein anderer Beleg hat am selben Tag dieselbe Bonkennung für {merchant_label}.")
    if _same_transcription(receipt, parsed):
        reasons.append("Ein bestätigter Beleg hat denselben Scantext.")
    if reparse and (parsed.review_reasons or reasons):
        detail = " ".join(reasons)
        raise ReceiptInputError(
            f"Der Beleg konnte nicht sicher neu ausgewertet werden. Die gespeicherten Daten bleiben erhalten. {detail}"
        )
    preserved = _reparse_lines_by_source(receipt, parsed) if reparse else {}
    receipt.purchase_date = parsed.purchase_date
    receipt.total = parsed.total
    receipt.status = Receipt.Status.REVIEW if reasons else Receipt.Status.CONFIRMED
    receipt.review_reason = " ".join(reasons)
    receipt.receipt_number = parsed.receipt_number
    receipt.merchant = parsed.merchant
    receipt.merchant_source = receipt.parse_source if parsed.merchant else ""
    receipt.branch = parsed.branch
    receipt.original_text = parsed.original_text
    receipt.parser_version = PARSER_VERSION
    # Match only on first import. A manually cleared link must stay cleared.
    extra_fields = []
    if parsed.receipt_time is not None:
        receipt.receipt_time = parsed.receipt_time
        extra_fields.append("receipt_time")
    if not reparse and not reasons and parsed.merchant in (Receipt.Merchant.FISCHERWIRT, Receipt.Merchant.DORFWIRT):
        receipt.restaurant, _ = Restaurant.objects.get_or_create(
            owner_id=receipt.owner_id, name=receipt.get_merchant_display(), address=parsed.branch,
        )
        extra_fields.append("restaurant")
    if not reparse and not reasons and parsed.purchase_date and module_active(receipt.owner, "vacations"):
        from vacations.models import Vacation

        matches = list(Vacation.objects.filter(
            source__owner_id=receipt.owner_id, status=Vacation.Status.CONFIRMED,
            start_date__lte=parsed.purchase_date, end_date__gte=parsed.purchase_date,
        ).order_by().values_list("pk", flat=True)[:2])
        if len(matches) == 1:
            receipt.vacation_id = matches[0]
            extra_fields.append("vacation")
    receipt.save(update_fields=[
        *extra_fields, "purchase_date", "total", "status", "review_reason", "receipt_number",
        "merchant", "merchant_source", "branch", "original_text", "parser_version",
    ])

    mappings = _manual_mappings(receipt) if not reparse else {}
    lines = []
    for position, parsed_line in enumerate(parsed.lines, start=1):
        line = ReceiptLine(receipt=receipt, position=position, **asdict(parsed_line))
        if line.kind == ReceiptLine.Kind.PRODUCT:
            previous = preserved.get((line.source_start, line.source_end, line.source_text)) if reparse else None
            if not reparse:
                mapping_key = (_normalize_label(line.description), line.quantity_unit)
                previous = mappings[mapping_key].popleft() if mappings[mapping_key] else None
            if reparse and previous:
                line.is_main_dish = previous.is_main_dish
                line.rating = previous.rating
                line.rating_comment = previous.rating_comment
            if previous and previous.manual_assignment:
                line.product_id = previous.product_id
                line.pack_size = previous.pack_size
                line.pack_unit = previous.pack_unit
                line.manual_assignment = True
            elif receipt.status == Receipt.Status.CONFIRMED:
                line.product_id = _product_for(receipt, line)
        lines.append(line)
    receipt.lines.all().delete()
    ReceiptLine.objects.bulk_create(lines)


def _extract_and_parse(data, *, netto_only=False):
    try:
        parse = parse_netto if netto_only else parse_receipt
        return parse(extract_pdf_text(data))
    except PdfExtractionError as exc:
        return ParsedReceipt(review_reasons=[str(exc)])


def validate_pdf(data):
    if not data or len(data) > MAX_PDF_BYTES:
        raise ReceiptInputError("Bitte ein PDF mit maximal 10 MiB auswählen.")
    if not data.startswith(b"%PDF-"):
        raise ReceiptInputError("Die Datei besitzt keinen gültigen PDF-Kopf.")


def _safe_filename(filename):
    name = re.split(r"[/\\]", str(filename))[-1]
    return "".join(character for character in name if character.isprintable())[:255] or "Kassenbon.pdf"


def gmail_source_id(message_id, filename, part_id=None):
    source = f"{message_id}\x00{filename}"
    if part_id is not None:
        source += f"\x00{part_id}"
    return sha256(source.encode("utf-8")).hexdigest()


@transaction.atomic
def register_ambiguous_gmail_sources(owner, source_ids):
    if not source_ids:
        return
    _lock_owner(owner.pk)
    AmbiguousGmailSource.objects.bulk_create(
        [AmbiguousGmailSource(owner=owner, source_id=source_id) for source_id in source_ids],
        ignore_conflicts=True,
    )
    existing = Receipt.objects.filter(owner=owner, has_pdf=False, assisted_source_id__in=source_ids)
    for receipt in existing.only("status", "review_reason"):
        if AMBIGUOUS_GMAIL_SOURCE in receipt.review_reason:
            continue
        receipt.status = Receipt.Status.REVIEW
        receipt.review_reason = f"{receipt.review_reason} {AMBIGUOUS_GMAIL_SOURCE}".strip()
        receipt.save(update_fields=["status", "review_reason"])


def _attach_original(receipt, data, content_hash):
    if receipt.has_pdf:
        if receipt.content_hash != content_hash:
            raise ReceiptInputError(DIFFERENT_ORIGINAL)
        return
    if Receipt.objects.filter(owner_id=receipt.owner_id, content_hash=content_hash).exists():
        raise ReceiptInputError("Dieses Original ist bereits einem anderen Beleg zugeordnet.")
    receipt.pdf = data
    receipt.has_pdf = True
    receipt.content_hash = content_hash
    receipt.save(update_fields=["pdf", "has_pdf", "content_hash"])


def _use_pdf_evidence(receipt, parsed):
    if receipt.parse_source == Receipt.ParseSource.ASSISTED and parsed and parsed.original_text:
        receipt.parse_source = Receipt.ParseSource.PDF
        receipt.save(update_fields=["parse_source"])
        _store_parse(receipt, parsed)


def import_receipt(owner, filename, data, *, assisted_source_id=None):
    data = bytes(data)
    validate_pdf(data)
    content_hash = sha256(data).hexdigest()
    existing = Receipt.objects.filter(owner=owner, content_hash=content_hash).defer("pdf", "original_text").first()
    if existing and not assisted_source_id:
        return existing, False
    parsed = None
    if not existing or existing.parse_source == Receipt.ParseSource.ASSISTED:
        parsed = _extract_and_parse(data, netto_only=bool(assisted_source_id))
    with transaction.atomic():
        _lock_owner(owner.pk)
        if assisted_source_id:
            linked = Receipt.objects.filter(owner=owner, assisted_source_id=assisted_source_id).first()
            if linked:
                _attach_original(linked, data, content_hash)
                _use_pdf_evidence(linked, parsed)
                return linked, False
        receipt, created = Receipt.objects.get_or_create(
            owner=owner, content_hash=content_hash, defaults={
                "filename": _safe_filename(filename), "pdf": data, "assisted_source_id": assisted_source_id,
            },
        )
        if created:
            _store_parse(receipt, parsed)
        else:
            if assisted_source_id and receipt.assisted_source_id is None:
                receipt.assisted_source_id = assisted_source_id
                receipt.save(update_fields=["assisted_source_id"])
            _use_pdf_evidence(receipt, parsed)
        return receipt, created


def _assisted_text_digest(text):
    normalized = "\n".join(line.rstrip() for line in text.splitlines()).strip("\n")
    return sha256(normalized.encode("utf-8")).hexdigest()


def _record_assisted_text(receipt, text_hash):
    recorded = receipt.assisted_text_hash
    if not recorded and receipt.parse_source in (Receipt.ParseSource.ASSISTED, Receipt.ParseSource.SCAN):
        recorded = _assisted_text_digest(receipt.original_text)
    if recorded and text_hash != recorded:
        raise ReceiptInputError("Für diese Quelle wurde bereits ein anderer Bontext gespeichert.")
    if not receipt.assisted_text_hash:
        receipt.assisted_text_hash = text_hash
        receipt.save(update_fields=["assisted_text_hash"])


def import_assisted_receipt(owner, filename, text, source_id, data=None):
    return _import_receipt_text(owner, filename, text, source_id, data, Receipt.ParseSource.ASSISTED)


def import_scanned_receipt(owner, filename, text, source_id, data=None):
    _validate_text_source_id(source_id)
    return _import_receipt_text(owner, filename, text, _scan_source_key(source_id), data, Receipt.ParseSource.SCAN)


def _scan_source_key(source_id):
    return "scan:" + sha256(source_id.encode("utf-8")).hexdigest()


@transaction.atomic
def complete_receipt_scan(owner, scan_id, text):
    _lock_owner(owner.pk)
    scan = ReceiptScan.objects.select_for_update().filter(owner=owner, pk=scan_id).exclude(
        status=ReceiptScan.Status.DISCARDED,
    ).first()
    if scan is None:
        raise ReceiptInputError("Scan nicht gefunden.")
    if scan.status == ReceiptScan.Status.COMPLETED and not scan.receipt_id:
        raise ReceiptInputError("Der zugehörige Beleg wurde gelöscht.")

    _validate_receipt_text(text)
    text_digest = _assisted_text_digest(text)
    source_key = _scan_source_key(f"inbox:{scan.capture_id}")
    if scan.transcription_digest:
        if text_digest != scan.transcription_digest:
            raise ReceiptInputError("Für diese Aufnahme wurde bereits ein anderer Bontext gespeichert.")
        receipt = scan.receipt
    else:
        receipt, _ = _import_receipt_text(
            owner, f"Bon-{scan.pk}.txt", text, source_key, None, Receipt.ParseSource.SCAN,
            match_inbox_duplicate=scan.status == ReceiptScan.Status.PENDING,
        )
        if scan.receipt_id and scan.receipt_id != receipt.pk:
            raise ReceiptInputError("Scan bereits einem anderen Beleg zugeordnet.")
        scan.receipt = receipt
        scan.status = ReceiptScan.Status.COMPLETED
        scan.transcription_digest = text_digest
        scan.save(update_fields=["receipt", "status", "transcription_digest"])
    return receipt, receipt.assisted_source_id != source_key


def _validate_text_source_id(source_id):
    if not source_id or len(source_id) > 255 or any(not c.isprintable() for c in source_id):
        raise ReceiptInputError("Eine eindeutige Quellkennung mit maximal 255 Zeichen ist erforderlich.")


def _validate_receipt_text(text):
    if not text.strip() or len(text.encode("utf-8")) >= MAX_TEXT_BYTES or "\x00" in text:
        raise ReceiptInputError("Der Belegtext ist leer oder überschreitet das Textlimit.")


def _import_receipt_text(owner, filename, text, source_id, data, source, *, match_inbox_duplicate=False):
    _validate_text_source_id(source_id)
    _validate_receipt_text(text)
    if data is not None:
        data = bytes(data)
        validate_pdf(data)
    source_digest = sha256(f"Assisted receipt source: {source_id}".encode("utf-8")).hexdigest()
    content_hash = sha256(data).hexdigest() if data is not None else source_digest
    text_hash = _assisted_text_digest(text)
    with transaction.atomic():
        _lock_owner(owner.pk)
        existing = Receipt.objects.filter(owner=owner, assisted_source_id=source_id).first()
        if (data is not None or (existing and existing.has_pdf)) and AmbiguousGmailSource.objects.filter(
            owner=owner, source_id=source_id,
        ).exists():
            raise ReceiptInputError(AMBIGUOUS_GMAIL_SOURCE)
        if existing:
            _record_assisted_text(existing, text_hash)
            if data is not None:
                _attach_original(existing, data, content_hash)
            return existing, False
        matching = Receipt.objects.filter(owner=owner, content_hash=content_hash).first()
        if matching:
            if matching.assisted_source_id is None:
                matching.assisted_source_id = source_id
                matching.save(update_fields=["assisted_source_id"])
            if matching.assisted_source_id == source_id:
                _record_assisted_text(matching, text_hash)
                if (
                    source == Receipt.ParseSource.SCAN and matching.parse_source == Receipt.ParseSource.PDF
                    and matching.status == Receipt.Status.REVIEW
                ):
                    matching.parse_source = source
                    matching.save(update_fields=["parse_source"])
                    _store_parse(matching, parse_receipt(text))
            return matching, False
        parse = parse_netto if source == Receipt.ParseSource.ASSISTED else parse_receipt
        parsed = parse(text)
        if match_inbox_duplicate:
            duplicate = _find_inbox_duplicate(owner, parsed)
            if duplicate is not None:
                return duplicate, False
        receipt = Receipt.objects.create(
            owner=owner,
            filename=_safe_filename(filename),
            pdf=data or b"",
            has_pdf=data is not None,
            content_hash=content_hash,
            assisted_source_id=source_id,
            assisted_text_hash=text_hash,
            parse_source=source,
        )
        _store_parse(receipt, parsed)
        return receipt, True


@transaction.atomic
def reparse_receipt(receipt):
    _lock_owner(receipt.owner_id)
    current = Receipt.objects.select_for_update().get(pk=receipt.pk, owner_id=receipt.owner_id)
    if current.parse_source == Receipt.ParseSource.PDF:
        parsed = _extract_and_parse(
            bytes(current.pdf), netto_only=bool(current.gmail_sender),
        )
    elif current.parse_source == Receipt.ParseSource.ASSISTED:
        parsed = parse_netto(current.original_text)
    else:
        parsed = parse_receipt(current.original_text)
    _store_parse(current, parsed, reparse=True)
    return current


@transaction.atomic
def assign_product(line, product, remember=False, pack_size=None, pack_unit=""):
    owner_id = line.receipt.owner_id
    _lock_owner(owner_id)
    line = ReceiptLine.objects.select_for_update().get(pk=line.pk, receipt__owner_id=owner_id)
    if line.kind != ReceiptLine.Kind.PRODUCT:
        raise ReceiptInputError("Nur Warenpositionen können einem Produkt zugeordnet werden.")
    if product is not None and product.owner_id != owner_id:
        raise ReceiptInputError("Das Produkt gehört zu einem anderen Konto.")
    if (pack_size is None) != (not pack_unit):
        raise ReceiptInputError("Für den Packungsinhalt sind Menge und Einheit erforderlich.")
    if pack_size is not None:
        pack_size = Decimal(pack_size)
        if (
            not pack_size.is_finite() or not 0 < pack_size < Decimal("1000000000")
            or pack_size != pack_size.quantize(Decimal(".001")) or pack_unit not in PACK_UNITS
            or line.quantity_unit != "St"
        ):
            raise ReceiptInputError("Der Packungsinhalt ist ungültig.")
        line.pack_size = pack_size
        line.pack_unit = pack_unit
    line.product = product
    line.manual_assignment = True
    line.save(update_fields=["product", "manual_assignment", "pack_size", "pack_unit"])
    if remember and product and line.receipt.merchant:
        ProductAlias.objects.update_or_create(
            owner_id=owner_id,
            merchant=line.receipt.merchant,
            description=_identity_label(line.description),
            quantity_unit=line.quantity_unit,
            defaults={"product": product, "confirmed": True},
        )
    return line
