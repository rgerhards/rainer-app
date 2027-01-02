import re
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Max, Min, OuterRef, Q, Subquery, Sum
from django.db.models.functions import ExtractYear
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST, require_http_methods, require_safe

from .forms import DishRatingForm, ReceiptNotesForm, ReceiptRatingForm
from .merchant_filter import MerchantFilter, current_merchant_filter, for_merchant, merchant_filter_context
from .models import GmailConnection, PaybackMessage, Product, Receipt, ReceiptLine, ReceiptScan
from .parser import MAX_PDF_BYTES, PACK_UNITS, article_discounts, is_netto_free_discount
from .periods import PurchasePeriod, month_end, month_key, month_label, month_offset, numeric_id, period_url, read_period
from .price_index import compare, product_observations
from .services import ReceiptInputError, assign_product, import_receipt, reparse_receipt


def _money(amount):
    if amount is None:
        return "—"
    return f"{amount:,.2f}".translate(str.maketrans(",.", ".,")) + " €"


def _decimal(value):
    if value is None:
        return ""
    return format(value.normalize(), "f").replace(".", ",")


def _spending_sums():
    # Sum deposits per receipt first so multiple positions cannot duplicate a receipt total.
    deposits = ReceiptLine.objects.filter(
        receipt_id=OuterRef("pk"), kind=ReceiptLine.Kind.DEPOSIT,
    ).order_by().values("receipt_id")
    return {
        "receipt_total": Sum("total"),
        "deposit_paid": Sum(Subquery(deposits.filter(amount__gt=0).annotate(value=Sum("amount")).values("value"))),
        "deposit_refunded": -Sum(
            Subquery(deposits.filter(amount__lt=0).annotate(value=Sum("amount")).values("value")),
        ),
    }


def _spending_amounts(totals):
    receipt_total = totals["receipt_total"]
    paid = (totals["deposit_paid"] or Decimal(0)).quantize(Decimal("0.01"))
    refunded = (totals["deposit_refunded"] or Decimal(0)).quantize(Decimal("0.01"))
    return {
        "amount": receipt_total.quantize(Decimal("0.01")) - paid + refunded if receipt_total is not None else None,
        "deposit_paid": paid,
        "deposit_refunded": refunded,
    }


def _snapshot_fields():
    return {
        **_spending_sums(),
        "count": Count("pk"),
        "first": Min("purchase_date"),
        "last": Max("purchase_date"),
    }


def _snapshot(receipts):
    snapshot = receipts.filter(status=Receipt.Status.CONFIRMED).aggregate(**_snapshot_fields())
    return {**snapshot, **_spending_amounts(snapshot)}


def _spending_chart(title, periods, daily_totals):
    bars = []
    for label, start, end in periods:
        days = [amounts for day, amounts in daily_totals.items() if start <= day <= end]
        known_amounts = [day["amount"] for day in days if day["amount"] is not None]
        total = sum(known_amounts, Decimal(0)) if known_amounts else None
        paid = sum(day["deposit_paid"] for day in days)
        refunded = sum(day["deposit_refunded"] for day in days)
        value = "Kein Betrag" if days else "Keine Belege"
        if total is not None:
            value = _money(total)
        bars.append({
            "label": label,
            "start": start,
            "end": end,
            "value": value,
            "deposit_paid": _money(paid),
            "deposit_refunded": _money(refunded),
            "has_deposit": bool(paid or refunded),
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
        start = month_offset(month, offset)
        months.append((month_label(start), start, month_end(start)))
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
    daily_totals = _daily_totals(for_merchant(receipts, merchant_filter))
    return [
        _spending_chart("Letzte 3 Kalendermonate", months, daily_totals),
        _spending_chart("Letzte 4 Kalenderwochen", weeks, daily_totals),
    ]


def _daily_totals(receipts):
    totals = receipts.values("purchase_date").annotate(**_spending_sums())
    return {row["purchase_date"]: _spending_amounts(row) for row in totals}


def _overview_spending(receipts, period):
    confirmed = receipts.filter(status=Receipt.Status.CONFIRMED)
    by_year = period.month_count > 24
    grouped = (
        confirmed.annotate(year=ExtractYear("purchase_date")).values("year").order_by("year")
        if by_year else confirmed.values("purchase_date")
    )
    totals = list(grouped.annotate(**_snapshot_fields()))
    # Roll up the same confirmed receipts used in the charts, before rounding individual groups.
    snapshot = {}
    for field in ("receipt_total", "deposit_paid", "deposit_refunded"):
        amounts = [row[field] for row in totals if row[field] is not None]
        snapshot[field] = sum(amounts) if amounts else None
    snapshot.update(
        count=sum(row["count"] for row in totals),
        first=min((row["first"] for row in totals), default=None),
        last=max((row["last"] for row in totals), default=None),
        **_spending_amounts(snapshot),
    )
    if by_year:
        for year in totals:
            year.update(_spending_amounts(year))
            year.update(
                value=_money(year["amount"]),
                paid_value=_money(year["deposit_paid"]),
                refunded_value=_money(year["deposit_refunded"]),
            )
        return snapshot, [], totals

    daily_totals = {row["purchase_date"]: _spending_amounts(row) for row in totals}
    months = [month_offset(period.start, offset) for offset in range(period.month_count)]
    charts = [_spending_chart(
        "Kalendermonate", [(month_label(day), day, month_end(day)) for day in months], daily_totals,
    )]
    if period.month_count == 1:
        weeks = []
        day = period.start
        while day <= period.end:
            end = day + timedelta(days=min(6 - day.weekday(), (period.end - day).days))
            iso_week = day.isocalendar()
            weeks.append((f"KW {iso_week.week:02d}/{iso_week.year}", day, end))
            if end == period.end:
                break
            day = end + timedelta(days=1)
        charts.append(_spending_chart("Kalenderwochen", weeks, daily_totals))
    return snapshot, charts, []


def dashboard_cards(request):
    def month_card():
        month = timezone.localdate().replace(day=1)
        receipts = for_merchant(Receipt.objects.filter(owner=request.user), MerchantFilter.NETTO)
        snapshot = _snapshot(receipts.filter(purchase_date__range=(month, timezone.localdate())))
        count = snapshot["count"]
        receipt_label = "bestätigter Beleg" if count == 1 else "bestätigte Belege"
        detail = f"{count} {receipt_label}" if count else ""
        if snapshot["deposit_paid"] or snapshot["deposit_refunded"]:
            paid, refunded = _money(snapshot["deposit_paid"]), _money(snapshot["deposit_refunded"])
            detail += f" · Pfand bezahlt {paid} · zurückerhalten {refunded}"
        return {
            "title": f"Netto ohne Pfand · {month_label(month)}",
            "value": _money(snapshot["amount"]) if count else "Keine erfassten Belege",
            "detail": detail,
            "url": period_url("purchases:overview", PurchasePeriod.month(month)) + "&haendler=netto",
            "symbol": "€",
        }

    yield {
        "key": "purchases.upload",
        "enabled_by_default": True,
        "type": "action",
        "title": "Kassenbon importieren",
        "description": "Kassenbons von Netto, EDEKA, REWE, ALDI SÜD, MPREIS und Ristorante Colosseo übernehmen.",
        "url": reverse("purchases:overview") + "#import",
        "art": "receipt",
    }
    yield {
        "key": "purchases.amount",
        "type": "card",
        "title": "Netto-Monatsausgaben ohne Pfand auf der Startseite anzeigen",
        "load": month_card,
    }
    yield {
        "type": "section",
        "template": "purchases/dashboard_spending.html",
        "load": lambda today: _spending_charts(request.user, today, MerchantFilter.NETTO),
    }


def _receipt_rows(receipt, period, page):
    lines = list(receipt.lines.select_related("product").order_by("position", "pk"))
    assignments = article_discounts(lines, receipt.merchant)
    overview_url = period_url("purchases:overview", period, receipt_id=receipt.pk, page=page)
    discounts_by_product = defaultdict(list)
    for discount_index, product_index in assignments.items():
        discounts_by_product[product_index].append(lines[discount_index])

    for index, line in enumerate(lines):
        if index in assignments:
            continue
        discounts = discounts_by_product.get(index, [])
        kind = line.get_kind_display()
        if line.kind == ReceiptLine.Kind.DEPOSIT and line.amount < 0:
            kind = "Pfanderstattung"
        elif is_netto_free_discount(receipt.merchant, line.description, line.amount):
            kind = ReceiptLine.Kind.DISCOUNT.label
        can_assign = line.kind == ReceiptLine.Kind.PRODUCT
        owned_product = can_assign and line.product and line.product.owner_id == receipt.owner_id
        yield {
            "line": line,
            "amount": _money(line.amount),
            "kind": kind,
            "discounts": [
                {"id": discount.pk, "description": discount.description, "amount": _money(discount.amount)}
                for discount in discounts
            ],
            "paid": _money(line.amount + sum(discount.amount for discount in discounts)) if discounts else "",
            "quantity": _decimal(line.quantity),
            "product_url": period_url(
                "purchases:product", period, args=[line.product_id], receipt_id=receipt.pk, page=page,
            )
            if owned_product else "",
            "assignment_url": f"{overview_url}&zuordnen={line.pk}#position-{line.pk}" if can_assign else "",
            "selected_product_id": line.product_id if owned_product else None,
            "can_assign": can_assign,
            "pack_size": _decimal(line.pack_size),
        }


@login_required
@require_safe
def overview(request):
    return _overview(request)


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
def detail(request, pk):
    if request.method == "POST" and request.POST.get("action") in ("receipt_rating", "dish_rating"):
        return _save_rating(request, pk)
    receipt = get_object_or_404(
        Receipt.objects.defer("pdf", "original_text"), owner=request.user, pk=pk,
    )
    form = ReceiptNotesForm(receipt, request.POST) if request.method == "POST" else None
    if form is not None and form.is_valid():
        receipt.comment = form.cleaned_data["comment"]
        receipt.is_warranty = form.cleaned_data["is_warranty"]
        fields = ["comment", "is_warranty"]
        if "vacation" in form.cleaned_data:
            receipt.vacation = form.cleaned_data["vacation"]
            fields.append("vacation")
        receipt.save(update_fields=fields)
        messages.success(request, "Belegnotizen gespeichert.")
        period, _ = read_period(request.POST, timezone.localdate())
        page = numeric_id(request.POST.get("seite"))
        return redirect(period_url("purchases:detail", period, args=[receipt.pk], page=page) + "#beleg")
    return _overview(request, selected_receipt=receipt, notes_form=form)


def _save_rating(request, pk):
    receipt_form, dish_form, dish_id = None, None, None
    with transaction.atomic():
        get_user_model().objects.select_for_update().only("pk").get(pk=request.user.pk)
        receipt = get_object_or_404(
            Receipt.objects.select_for_update().defer("pdf", "original_text"), owner=request.user, pk=pk,
        )
        if request.POST["action"] == "receipt_rating":
            receipt_form = ReceiptRatingForm(receipt, request.POST)
            form = receipt_form
            if form.is_valid():
                receipt.restaurant = form.cleaned_data["restaurant"]
                receipt.rating = form.cleaned_data["rating"]
                receipt.rating_comment = form.cleaned_data["rating_comment"]
                receipt.save(update_fields=["restaurant", "rating", "rating_comment"])
        else:
            if not receipt.restaurant_id or receipt.restaurant.owner_id != receipt.owner_id:
                raise Http404
            dish_id = numeric_id(request.POST.get("line_id"))
            dish = get_object_or_404(
                receipt.lines.select_for_update(), pk=dish_id, kind=ReceiptLine.Kind.PRODUCT,
            )
            dish_form = DishRatingForm(dish, request.POST)
            form = dish_form
            if form.is_valid():
                dish.is_main_dish = form.cleaned_data["is_main_dish"]
                dish.rating = form.cleaned_data["rating"] if dish.is_main_dish else None
                dish.rating_comment = form.cleaned_data["rating_comment"] if dish.is_main_dish else None
                dish.save(update_fields=["is_main_dish", "rating", "rating_comment"])
    if form.errors:
        return _overview(
            request, selected_receipt=receipt, receipt_rating_form=receipt_form, dish_form=dish_form, dish_id=dish_id,
        )
    messages.success(request, "Bewertung gespeichert.")
    period, _ = read_period(request.POST, timezone.localdate())
    page = numeric_id(request.POST.get("seite"))
    anchor = f"#position-{dish_id}" if dish_id else "#belegbewertung"
    return redirect(period_url("purchases:detail", period, args=[receipt.pk], page=page) + anchor)


def _overview(request, *, selected_receipt=None, notes_form=None, receipt_rating_form=None,
              dish_form=None, dish_id=None):
    merchant_filter = current_merchant_filter(request)
    today = timezone.localdate()
    params = request.POST if request.method == "POST" else request.GET
    period, period_error = read_period(params, today)
    page_number = numeric_id(params.get("seite"))
    if selected_receipt and selected_receipt.purchase_date and not period.includes(selected_receipt.purchase_date):
        period, page_number = PurchasePeriod.month(selected_receipt.purchase_date), None
    owned_receipts = Receipt.objects.filter(owner=request.user).defer("pdf", "original_text")
    scoped_receipts = for_merchant(owned_receipts, merchant_filter)
    date_range = Q(purchase_date__range=(period.start, period.end))
    undated_review = Q(status=Receipt.Status.REVIEW, purchase_date__isnull=True)
    receipts = scoped_receipts.filter(date_range)
    visible = scoped_receipts.filter(date_range | undated_review)
    paginator = Paginator(visible.order_by(F("purchase_date").desc(nulls_last=True), "-pk"), 50)
    page = paginator.get_page(page_number or 1)
    receipt_list = list(page)
    requested_id = numeric_id(request.GET.get("beleg"))
    selected = selected_receipt
    if selected is None and requested_id:
        selected = visible.filter(pk=requested_id).first()
    if requested_id and selected is None and not owned_receipts.filter(pk=requested_id).exists():
        raise Http404
    if selected is None:
        selected = next(
            (receipt for receipt in receipt_list if receipt.status == Receipt.Status.CONFIRMED),
            receipt_list[0] if receipt_list else None,
        )
    linked_vacation = None
    linked_restaurant = None
    if selected is not None:
        if notes_form is None:
            notes_form = ReceiptNotesForm(selected)
        if selected.vacation_id and "vacation" in notes_form.fields:
            linked_vacation = notes_form.fields["vacation"].queryset.filter(pk=selected.vacation_id).first()
        if receipt_rating_form is None:
            receipt_rating_form = ReceiptRatingForm(selected)
        if selected.restaurant_id:
            linked_restaurant = receipt_rating_form.fields["restaurant"].queryset.filter(
                pk=selected.restaurant_id,
            ).first()
    selected_rows = list(_receipt_rows(selected, period, page.number)) if selected else []
    assignable_rows = [row for row in selected_rows if row["can_assign"]]
    if linked_restaurant:
        requested_dish = dish_id or numeric_id(request.GET.get("gericht"))
        detail_url = period_url("purchases:detail", period, args=[selected.pk], page=page.number)
        for row in assignable_rows:
            line_id = row["line"].pk
            row["dish_url"] = f"{detail_url}&gericht={line_id}#position-{line_id}"
            if line_id == requested_dish:
                row["dish_form"] = dish_form if dish_form is not None else DishRatingForm(row["line"])
    requested_assignment = numeric_id(request.GET.get("zuordnen"))
    assignment_id = next(
        (row["line"].pk for row in assignable_rows if row["line"].pk == requested_assignment), None,
    )
    previous, following = period.adjacent(-1), period.adjacent(1)
    snapshot, spending_charts, yearly_spending = _overview_spending(receipts, period)
    selected_id = selected.pk if selected else None
    linked_scan_ids = ()
    if selected:
        linked_scan_ids = selected.scans.filter(owner=request.user, status=ReceiptScan.Status.COMPLETED).order_by(
            "-pk",
        ).values_list("pk", flat=True)
    context = {
        "period": period,
        "period_error": period_error,
        "show_current_month_link": period != PurchasePeriod.month(today),
        "start_month": month_key(period.start),
        "end_month": month_key(period.last_month),
        **merchant_filter_context(merchant_filter),
        "selected_id": selected_id,
        "spending_charts": spending_charts,
        "yearly_spending": yearly_spending,
        "prev_url": period_url("purchases:overview", previous) if previous else "",
        "next_url": period_url("purchases:overview", following) if following else "",
        "prices_url": period_url("purchases:prices", period, receipt_id=selected_id, page=page.number),
        "summary": snapshot,
        "period_total": _money(snapshot["amount"]),
        "period_deposit_paid": _money(snapshot["deposit_paid"]) if snapshot["count"] else "—",
        "period_deposit_refunded": _money(snapshot["deposit_refunded"]) if snapshot["count"] else "—",
        "review_count": visible.filter(status=Receipt.Status.REVIEW).count(),
        "receipt_page": page,
        "receipt_page_number": page.number,
        "prev_page": period_url("purchases:overview", period, page=page.previous_page_number()) + "#belege"
        if page.has_previous() else "",
        "next_page": period_url("purchases:overview", period, page=page.next_page_number()) + "#belege"
        if page.has_next() else "",
        "receipt_rows": [
            {
                "receipt": receipt,
                "url": period_url("purchases:overview", period, receipt_id=receipt.pk, page=page.number) + "#beleg",
                "amount": _money(receipt.total),
            }
            for receipt in receipt_list
        ],
        "selected": selected,
        "linked_scan_ids": linked_scan_ids,
        "selected_amount": _money(selected.total) if selected else "",
        "notes_form": notes_form,
        "linked_vacation": linked_vacation,
        "receipt_rating_form": receipt_rating_form,
        "linked_restaurant": linked_restaurant,
        "selected_rows": selected_rows,
        "assignment_id": assignment_id,
        "has_assignable_rows": bool(assignable_rows),
        "products": Product.objects.filter(owner=request.user).order_by("name", "variant").values(
            "pk", "name", "variant",
        ) if assignable_rows else [],
        "pack_units": sorted(PACK_UNITS),
        "gmail": GmailConnection.objects.filter(owner=request.user).only(
            "last_success", "payback_points", "payback_received",
        ).first(),
    }
    gmail = context["gmail"]
    latest = PaybackMessage.objects.filter(owner=request.user).order_by("-received_at", "-pk").first()
    if gmail and gmail.payback_received and (not latest or gmail.payback_received >= latest.received_at):
        points, received = gmail.payback_points, gmail.payback_received
    elif latest:
        points, received = latest.points, latest.received_at
    else:
        points, received = None, None
    if points is not None:
        context.update(payback_points=points, payback_received=received, payback_value=_money(Decimal(points) / 100))
    return render(request, "purchases/overview.html", context)


@login_required
@require_safe
def product(request, pk):
    product = get_object_or_404(Product, owner=request.user, pk=pk)
    merchant_filter = current_merchant_filter(request)
    period, _ = read_period(request.GET, timezone.localdate())
    page = numeric_id(request.GET.get("seite"))
    receipt_id = numeric_id(request.GET.get("beleg"))
    receipt = for_merchant(
        Receipt.objects.filter(owner=request.user, pk=receipt_id), merchant_filter,
    ).only("pk", "purchase_date").first() if receipt_id else None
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
            "receipt_url": _receipt_url(
                period, line.receipt, page if line.receipt_id == receipt_id else None,
            ) + "#beleg",
        })
    return render(request, "purchases/product.html", {
        "product": product,
        "period": period,
        "receipt_page_number": page,
        "selected_id": receipt.pk if receipt else "",
        **merchant_filter_context(merchant_filter),
        "observations": observations,
        "back_url": period_url(
            "purchases:overview", period, receipt_id=receipt.pk if receipt else None, page=page,
        ) + ("#beleg" if receipt else ""),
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


def _receipt_url(period, receipt, page):
    if receipt.purchase_date and not period.includes(receipt.purchase_date):
        period, page = PurchasePeriod.month(receipt.purchase_date), None
    return period_url("purchases:overview", period, receipt_id=receipt.pk, page=page)


@login_required
@require_POST
def upload(request):
    period, _ = read_period(request.POST, timezone.localdate())
    overview_url = period_url("purchases:overview", period)
    uploaded = request.FILES.get("pdf")
    if uploaded is None:
        messages.error(request, "Bitte wähle einen PDF-Kassenbon aus.")
        return redirect(overview_url + "#import")
    if uploaded.size > MAX_PDF_BYTES:
        messages.error(request, "Der Kassenbon ist größer als 10 MB.")
        return redirect(overview_url + "#import")
    try:
        receipt, created = import_receipt(request.user, uploaded.name, uploaded.read())
    except ReceiptInputError:
        messages.error(request, "Die Datei konnte nicht als PDF-Kassenbon übernommen werden.")
        return redirect(overview_url + "#import")
    if not created:
        messages.info(request, "Dieser Kassenbon ist bereits vorhanden.")
    elif receipt.status == Receipt.Status.CONFIRMED:
        messages.success(request, "Kassenbon importiert.")
    else:
        messages.warning(request, "Kassenbon importiert. Er wartet auf Prüfung.")
    return redirect(_receipt_url(period, receipt, numeric_id(request.POST.get("seite"))) + "#beleg")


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
    period, _ = read_period(request.POST, timezone.localdate())
    if receipt.has_pdf or receipt.assisted_source_id:
        try:
            receipt = reparse_receipt(receipt)
        except ReceiptInputError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Kassenbon erneut ausgewertet.")
    return redirect(_receipt_url(period, receipt, numeric_id(request.POST.get("seite"))) + "#beleg")


@login_required
@require_POST
def map_product(request, pk):
    line = get_object_or_404(
        ReceiptLine.objects.select_related("receipt").defer("receipt__pdf", "receipt__original_text"),
        pk=pk, receipt__owner=request.user, kind=ReceiptLine.Kind.PRODUCT,
    )
    period, _ = read_period(request.POST, timezone.localdate())
    return_url = _receipt_url(period, line.receipt, numeric_id(request.POST.get("seite"))) + "#position-" + str(line.pk)
    selected_id = request.POST.get("product", "")
    new_name = request.POST.get("name", "").strip()
    if not new_name and "product" not in request.POST:
        messages.error(request, "Die Zuordnung konnte nicht gespeichert werden.")
        return redirect(return_url)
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
                Product, owner=request.user, pk=numeric_id(selected_id),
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


