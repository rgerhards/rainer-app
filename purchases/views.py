import re
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Max, Min, Sum
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST, require_safe

from .merchant_filter import MerchantFilter, current_merchant_filter, for_merchant, merchant_filter_context
from .models import GmailConnection, Product, Receipt, ReceiptLine
from .parser import MAX_PDF_BYTES, PACK_UNITS
from .price_index import compare, product_observations
from .services import ReceiptInputError, assign_product, import_receipt, reparse_receipt


MONTHS = (
    "Januar", "Februar", "März", "April", "Mai", "Juni", "Juli",
    "August", "September", "Oktober", "November", "Dezember",
)


def _month_label(day):
    return f"{MONTHS[day.month - 1]} {day.year}"


def _money(amount):
    if amount is None:
        return "—"
    return f"{amount:,.2f}".translate(str.maketrans(",.", ".,")) + " €"


def _decimal(value):
    if value is None:
        return ""
    return format(value.normalize(), "f").replace(".", ",")


def _month(raw_value):
    if re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", raw_value or ""):
        year, month = map(int, raw_value.split("-"))
        if 1 <= year <= 9999:
            return date(year, month, 1)
    return timezone.localdate().replace(day=1)


def _month_key(day):
    return day.isoformat()[:7]


def _move_month(day, delta):
    full_month = day.year * 12 + day.month - 1 + delta
    year, month = divmod(full_month, 12)
    return date(year, month + 1, 1) if 1 <= year <= 9999 else None


def _month_receipts(receipts, first_day):
    last_day = first_day.replace(day=monthrange(first_day.year, first_day.month)[1])
    return receipts.filter(purchase_date__range=(first_day, last_day))


def _snapshot(receipts):
    return receipts.filter(status=Receipt.Status.CONFIRMED).aggregate(
        amount=Sum("total"), count=Count("id"), first=Min("purchase_date"),
        last=Max("purchase_date"),
    )


def _overview_url(month, receipt=None):
    params = {"monat": month}
    if receipt is not None:
        params["beleg"] = receipt.pk
    return f"{reverse('purchases:overview')}?{urlencode(params)}"


def _product_url(product, month, receipt):
    query = urlencode({"monat": month, "beleg": receipt.pk})
    return f"{reverse('purchases:product', args=[product.pk])}?{query}"


def _numeric_id(value):
    if re.fullmatch(r"[0-9]{1,18}", value or ""):
        return int(value)
    return None


def _spending_chart(title, periods, daily_totals):
    bars = []
    for label, start, end in periods:
        amounts = [amount for day, amount in daily_totals.items() if start <= day <= end]
        known_amounts = [amount for amount in amounts if amount is not None]
        total = sum(known_amounts, Decimal(0)) if known_amounts else None
        value = "Kein Betrag" if amounts else "Keine Belege"
        if total is not None:
            value = _money(total)
        bars.append({
            "label": label,
            "start": start,
            "end": end,
            "value": value,
            "magnitude": abs(total) if total is not None else 0,
            "negative": total is not None and total < 0,
            "zero": total == 0,
        })
    return {
        "title": title,
        "bars": bars,
        "maximum": max(bar["magnitude"] for bar in bars) or 1,
        "signed": any(bar["negative"] for bar in bars),
    }


def _spending_charts(owner, today, merchant_filter):
    month = today.replace(day=1)
    monday = today - timedelta(days=today.weekday())
    months = []
    for offset in range(-2, 1):
        start = _move_month(month, offset)
        end = start.replace(day=monthrange(start.year, start.month)[1])
        months.append((_month_label(start), start, end))
    weeks = []
    for offset in range(-3, 1):
        start = monday + timedelta(weeks=offset)
        end = start + timedelta(days=6)
        iso_week = start.isocalendar()
        weeks.append((f"KW {iso_week.week:02d}/{iso_week.year}", start, end))

    receipts = Receipt.objects.filter(
        owner=owner, status=Receipt.Status.CONFIRMED,
        purchase_date__range=(min(months[0][1], weeks[0][1]), today),
    )
    totals = for_merchant(receipts, merchant_filter).values("purchase_date").annotate(
        amount=Sum("total"),
    ).values_list("purchase_date", "amount")
    daily_totals = {
        day: amount.quantize(Decimal("0.01")) if amount is not None else None
        for day, amount in totals
    }
    return [
        _spending_chart("Letzte 3 Kalendermonate", months, daily_totals),
        _spending_chart("Letzte 4 Kalenderwochen", weeks, daily_totals),
    ]


def dashboard_cards(request):
    def month_card():
        month = timezone.localdate().replace(day=1)
        receipts = for_merchant(Receipt.objects.filter(owner=request.user), MerchantFilter.NETTO)
        snapshot = _snapshot(_month_receipts(receipts, month))
        count = snapshot["count"]
        receipt_label = "bestätigter Beleg" if count == 1 else "bestätigte Belege"
        return {
            "title": f"Netto · {_month_label(month)}",
            "value": _money(snapshot["amount"]) if count else "Keine erfassten Belege",
            "detail": f"{count} {receipt_label}" if count else "",
            "url": _overview_url(_month_key(month)),
            "symbol": "€",
        }

    yield {
        "key": "purchases.upload",
        "enabled_by_default": True,
        "type": "action",
        "title": "Kassenbon importieren",
        "description": "Netto- und EDEKA-Kassenbons übernehmen und Einkäufe im Monatsverlauf ansehen.",
        "button": "PDF importieren",
        "url": reverse("purchases:overview") + "#import",
        "art": "receipt",
    }
    yield {
        "key": "purchases.amount",
        "type": "card",
        "title": "Netto-Monatsbetrag auf der Startseite anzeigen",
        "load": month_card,
    }
    yield {
        "type": "section",
        "template": "purchases/dashboard_spending.html",
        "load": lambda today: _spending_charts(request.user, today, MerchantFilter.NETTO),
    }


def _receipt_rows(receipt, month_key, products):
    for line in receipt.lines.select_related("product").order_by("position", "pk"):
        yield {
            "line": line,
            "amount": _money(line.amount),
            "quantity": _decimal(line.quantity),
            "product_url": _product_url(line.product, month_key, receipt)
            if line.product and line.product.owner_id == receipt.owner_id else "",
            "products": products if line.kind == ReceiptLine.Kind.PRODUCT else [],
            "can_assign": line.kind == ReceiptLine.Kind.PRODUCT,
            "pack_size": _decimal(line.pack_size),
        }


@login_required
@require_safe
def overview(request):
    merchant_filter = current_merchant_filter(request)
    month = _month(request.GET.get("monat"))
    month_key = _month_key(month)
    owned_receipts = Receipt.objects.filter(owner=request.user).defer("pdf", "original_text")
    scoped_receipts = for_merchant(owned_receipts, merchant_filter)
    receipts = _month_receipts(scoped_receipts, month)
    snapshot = _snapshot(receipts)
    review_rows = scoped_receipts.filter(status=Receipt.Status.REVIEW, purchase_date__isnull=True)
    month_rows = receipts.order_by("-purchase_date", "-pk")
    receipt_list = [*month_rows, *review_rows.order_by("-pk")]
    requested_id = _numeric_id(request.GET.get("beleg"))
    selected = scoped_receipts.filter(pk=requested_id).first() if requested_id else None
    if requested_id and selected is None and not owned_receipts.filter(pk=requested_id).exists():
        raise Http404
    if selected is None:
        selected = next(
            (receipt for receipt in receipt_list if receipt.status == Receipt.Status.CONFIRMED),
            receipt_list[0] if receipt_list else None,
        )
    products = list(Product.objects.filter(owner=request.user).order_by("name", "variant"))
    prev_month = _move_month(month, -1)
    next_month = _move_month(month, 1)
    context = {
        "month": month_key,
        "month_label": _month_label(month),
        **merchant_filter_context(merchant_filter),
        "selected_id": selected.pk if selected else "",
        "spending_charts": _spending_charts(request.user, timezone.localdate(), merchant_filter),
        "prev_url": _overview_url(_month_key(prev_month)) if prev_month else "",
        "next_url": _overview_url(_month_key(next_month)) if next_month else "",
        "summary": snapshot,
        "month_total": _money(snapshot["amount"]),
        "review_count": receipts.filter(status=Receipt.Status.REVIEW).count() + review_rows.count(),
        "receipt_rows": [
            {"receipt": receipt, "url": _overview_url(month_key, receipt) + "#beleg",
             "amount": _money(receipt.total)}
            for receipt in receipt_list
        ],
        "selected": selected,
        "selected_amount": _money(selected.total) if selected else "",
        "selected_rows": list(_receipt_rows(selected, month_key, products)) if selected else [],
        "pack_units": sorted(PACK_UNITS),
        "gmail": GmailConnection.objects.filter(owner=request.user).only("last_success").first(),
    }
    return render(request, "purchases/overview.html", context)


@login_required
@require_safe
def product(request, pk):
    product = get_object_or_404(Product, owner=request.user, pk=pk)
    merchant_filter = current_merchant_filter(request)
    month = _month_key(_month(request.GET.get("monat")))
    receipt_id = _numeric_id(request.GET.get("beleg"))
    receipt = for_merchant(
        Receipt.objects.filter(owner=request.user, pk=receipt_id), merchant_filter,
    ).only("pk").first() if receipt_id else None
    lines = list(product_observations(request.user, merchant_filter).filter(product=product).order_by(
        "receipt__purchase_date", "receipt_id", "position",
    ))
    comparison = compare(lines)
    unit, prices, change = comparison.unit, comparison.prices, comparison.change
    observations = []
    for line in reversed(lines):
        observations.append({
            "line": line,
            "size": _decimal(line.pack_size),
            "per_pack": _money(line.price_per_pack),
            "per_unit": _money(line.normalized_unit_price),
            "receipt_url": _overview_url(_month_key(line.receipt.purchase_date), line.receipt) + "#beleg",
        })
    return render(request, "purchases/product.html", {
        "product": product,
        "month": month,
        "selected_id": receipt.pk if receipt else "",
        **merchant_filter_context(merchant_filter),
        "observations": observations,
        "back_url": _overview_url(month, receipt) + ("#beleg" if receipt else ""),
        "period_start": lines[0].receipt.purchase_date if lines else None,
        "period_end": lines[-1].receipt.purchase_date if lines else None,
        "unit": unit,
        "latest": _money(prices[-1]) if prices else "",
        "change": f"{change:+.1f}".replace(".", ",") + " %" if change is not None else "",
        "chart": [
            {"date": line.receipt.purchase_date.isoformat(), "value": float(price)}
            for line, price in zip(lines, prices)
        ],
    })


@login_required
@require_POST
def upload(request):
    month = _month_key(_month(request.POST.get("monat")))
    uploaded = request.FILES.get("pdf")
    if uploaded is None:
        messages.error(request, "Bitte wähle einen PDF-Kassenbon aus.")
        return redirect(_overview_url(month) + "#import")
    if uploaded.size > MAX_PDF_BYTES:
        messages.error(request, "Der Kassenbon ist größer als 10 MB.")
        return redirect(_overview_url(month) + "#import")
    try:
        receipt, created = import_receipt(request.user, uploaded.name, uploaded.read())
    except ReceiptInputError:
        messages.error(request, "Die Datei konnte nicht als PDF-Kassenbon übernommen werden.")
        return redirect(_overview_url(month) + "#import")
    if not created:
        messages.info(request, "Dieser Kassenbon ist bereits vorhanden.")
    elif receipt.status == Receipt.Status.CONFIRMED:
        messages.success(request, "Kassenbon importiert.")
    else:
        messages.warning(request, "Kassenbon importiert. Er wartet auf Prüfung.")
    month = _month_key(receipt.purchase_date) if receipt.purchase_date else month
    return redirect(_overview_url(month, receipt) + "#beleg")


@login_required
@require_safe
def download(request, pk):
    receipt = get_object_or_404(Receipt, owner=request.user, pk=pk)
    if not receipt.has_pdf or not receipt.pdf:
        raise Http404
    response = FileResponse(BytesIO(receipt.pdf), content_type="application/pdf",
                            as_attachment=True, filename=receipt.filename)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@login_required
@require_POST
def reparse(request, pk):
    receipt = get_object_or_404(Receipt, owner=request.user, pk=pk)
    month = _month_key(_month(request.POST.get("monat")))
    if receipt.has_pdf or receipt.assisted_source_id:
        try:
            reparse_receipt(receipt)
        except ReceiptInputError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Kassenbon erneut ausgewertet.")
    return redirect(_overview_url(month, receipt) + "#beleg")


@login_required
@require_POST
def map_product(request, pk):
    line = get_object_or_404(
        ReceiptLine.objects.select_related("receipt").defer("receipt__pdf", "receipt__original_text"),
        pk=pk, receipt__owner=request.user, kind=ReceiptLine.Kind.PRODUCT,
    )
    month = _month_key(_month(request.POST.get("monat")))
    return_url = _overview_url(month, line.receipt) + "#position-" + str(line.pk)
    selected_id = request.POST.get("product", "")
    new_name = request.POST.get("name", "").strip()
    variant = request.POST.get("variant", "").strip()
    pack_unit = request.POST.get("pack_unit", "")
    raw_size = request.POST.get("pack_size", "").strip().replace(",", ".")
    pack_size = None
    try:
        if raw_size:
            if not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,3})?", raw_size):
                raise ValueError
            pack_size = Decimal(raw_size)
            if pack_size <= 0 or pack_unit not in PACK_UNITS:
                raise ValueError
        elif pack_unit:
            raise ValueError
    except (InvalidOperation, ValueError):
        messages.error(request, "Gib einen positiven Packungsinhalt mit Einheit an.")
        return redirect(return_url)
    if len(new_name) > 255 or len(variant) > 120:
        messages.error(request, "Der Produktname oder die Variante ist zu lang.")
        return redirect(return_url)
    with transaction.atomic():
        if new_name:
            get_user_model().objects.select_for_update().only("pk").get(pk=request.user.pk)
            identity = {"owner": request.user, "name": new_name, "variant": variant}
            product = Product.objects.filter(**identity).order_by("pk").first()
            if product is None:
                product = Product.objects.create(**identity)
        elif selected_id:
            product = get_object_or_404(
                Product, owner=request.user, pk=_numeric_id(selected_id),
            )
        else:
            product = None
        try:
            assign_product(line, product, remember=request.POST.get("remember") == "yes",
                           pack_size=pack_size, pack_unit=pack_unit)
        except (ReceiptInputError, ReceiptLine.DoesNotExist):
            transaction.set_rollback(True)
            messages.error(request, "Die Zuordnung konnte nicht gespeichert werden.")
            return redirect(return_url)
    messages.success(request, "Produktzuordnung gespeichert.")
    return redirect(return_url)


