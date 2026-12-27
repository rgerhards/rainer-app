from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, OuterRef, Prefetch, Subquery, prefetch_related_objects
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from . import access, importer
from .forms import (
    AdditionalPurchaseForm, AssetForm, BulkValuationForm, DepotForm, DepotShareForm, ImportForm, InstitutionForm,
    TransactionForm, ValuationForm,
)
from .models import DepotShare, ImportRun, MarketPrice, Valuation
from .stats import Portfolio, chart, chart_entries
from .templatetags.finance import euro

EDIT_METHODS = ["GET", "HEAD", "POST"]


@login_required
@require_safe
def overview(request):
    today = timezone.localdate()
    portfolio = Portfolio(request.user, today)
    empty = list(access.depots(request.user).exclude(assets__owner=request.user))
    prefetch_related_objects(
        [asset.account for asset in portfolio.assets] + empty,
        Prefetch("shares", queryset=DepotShare.objects.select_related("recipient")),
    )
    grouping = "klasse" if request.GET.get("gruppe") == "klasse" else "bank"
    groups, yearly_groups = portfolio.yearly_by("klasse" if grouping == "klasse" else "bank")
    timeline = portfolio.timeline()
    return render(request, "investments/overview.html", {
        "portfolio": portfolio,
        "totals": portfolio.totals(),
        "by_institution": portfolio.by_institution(),
        "by_class": portfolio.by_asset_class(),
        "by_account": portfolio.by_account(),
        "chart": chart(timeline),
        "timeline_last": timeline[-1] if timeline else None,
        "yearly": portfolio.yearly(),
        "grouping": grouping,
        "yearly_groups": groups,
        "yearly_group_rows": yearly_groups,
        "stale": portfolio.stale_positions(),
        "unvalued": portfolio.unvalued_positions(),
        "has_institutions": access.institutions(request.user).exists(),
        "has_accounts": access.depots(request.user).exists(),
        "empty_depots": empty,
        "shared_depots": access.shared_depots(request.user),
        "today": today,
    })


def _edit(request, form, *, title, back_url, back_label, success, redirect_to, delete_url=None):
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                saved = form.save_all() if hasattr(form, "save_all") else form.save()
        except IntegrityError:
            form.add_error(None, "Ein gleichnamiger Eintrag existiert bereits.")
        else:
            messages.success(request, success(saved) if callable(success) else success)
            return redirect(redirect_to(saved) if callable(redirect_to) else redirect_to)
    return render(request, "investments/form.html", {
        "form": form, "title": title, "back_url": back_url, "back_label": back_label, "delete_url": delete_url,
    })


def _delete(request, obj, *, title, description, back_url, redirect_to, success, blocked=""):
    if request.method == "POST" and not blocked:
        obj.delete()
        messages.success(request, success)
        return redirect(redirect_to)
    return render(request, "investments/confirm_delete.html", {
        "title": title, "description": description, "back_url": back_url, "blocked": blocked,
    })


def _data(request):
    return (request.POST, request.FILES) if request.method == "POST" else (None, None)


OVERVIEW = "investments:overview"


# Banken ---------------------------------------------------------------
@login_required
@require_http_methods(EDIT_METHODS)
def institution_create(request):
    form = InstitutionForm(*_data(request), user=request.user)
    return _edit(request, form, title="Bank hinzufügen", back_url=reverse(OVERVIEW), back_label="Geldanlagen",
                 success="Bank gespeichert.", redirect_to=lambda _: reverse("investments:account_create"))


@login_required
@require_http_methods(EDIT_METHODS)
def institution_edit(request, pk):
    institution = get_object_or_404(access.institutions(request.user), pk=pk)
    form = InstitutionForm(*_data(request), instance=institution, user=request.user)
    return _edit(request, form, title="Bank bearbeiten", back_url=reverse(OVERVIEW), back_label="Geldanlagen",
                 success="Bank gespeichert.", redirect_to=reverse(OVERVIEW),
                 delete_url=reverse("investments:institution_delete", args=[pk]))


@login_required
@require_http_methods(EDIT_METHODS)
def institution_delete(request, pk):
    institution = get_object_or_404(access.institutions(request.user), pk=pk)
    blocked = "Die Bank hat noch Depots oder Verträge. Bitte zuerst diese löschen." \
        if institution.accounts.exists() else ""
    return _delete(request, institution, title=f"{institution.name} löschen",
                   description="Die Bank wird entfernt.", back_url=reverse("investments:institution_edit", args=[pk]),
                   redirect_to=reverse(OVERVIEW), success="Bank gelöscht.", blocked=blocked)


# Depots und Verträge --------------------------------------------------
@login_required
@require_http_methods(EDIT_METHODS)
def account_create(request):
    if not access.institutions(request.user).exists():
        messages.info(request, "Lege zuerst die Bank an.")
        return redirect("investments:institution_create")
    form = DepotForm(*_data(request), user=request.user)
    return _edit(request, form, title="Depot oder Vertrag hinzufügen", back_url=reverse(OVERVIEW),
                 back_label="Geldanlagen", success="Depot gespeichert.",
                 redirect_to=lambda account: reverse("investments:asset_create") + f"?depot={account.pk}")


@login_required
@require_http_methods(EDIT_METHODS)
def account_edit(request, pk):
    account = get_object_or_404(access.depots(request.user), pk=pk)
    form = DepotForm(*_data(request), instance=account, user=request.user)
    return _edit(request, form, title="Depot oder Vertrag bearbeiten", back_url=reverse(OVERVIEW),
                 back_label="Geldanlagen", success="Depot gespeichert.", redirect_to=reverse(OVERVIEW),
                 delete_url=reverse("investments:account_delete", args=[pk]))


@login_required
@require_http_methods(EDIT_METHODS)
def account_delete(request, pk):
    account = get_object_or_404(access.depots(request.user), pk=pk)
    count = account.assets.count()
    return _delete(request, account, title=f"{account} löschen",
                   description=f"Mit dem Depot werden {count} Anlagen samt allen Werten und Buchungen gelöscht.",
                   back_url=reverse("investments:account_edit", args=[pk]), redirect_to=reverse(OVERVIEW),
                   success="Depot gelöscht.")


@login_required
@require_http_methods(EDIT_METHODS)
def account_shares(request, pk):
    depot = get_object_or_404(access.depots(request.user), pk=pk)
    form = DepotShareForm(request.POST if request.method == "POST" else None, owner=request.user)
    if request.method == "POST" and form.is_valid():
        depot.shares.get_or_create(recipient=form.cleaned_data["username"])
        messages.success(request, "Lesefreigabe gespeichert.")
        return redirect("investments:account_shares", pk=pk)
    return render(request, "investments/account_shares.html", {
        "depot": depot,
        "form": form,
        "shares": depot.shares.select_related("recipient").order_by("recipient__username"),
    })


@login_required
@require_POST
def account_share_revoke(request, pk, share_id):
    depot = get_object_or_404(access.depots(request.user), pk=pk)
    share = get_object_or_404(depot.shares, pk=share_id)
    share.delete()
    messages.success(request, "Lesefreigabe widerrufen.")
    if request.POST.get("next") == "settings" or "investments" not in request.account.module_keys:
        return redirect("sharing_settings")
    return redirect("investments:account_shares", pk=pk)


@login_required
@require_safe
def shared_depot(request, pk):
    depot = get_object_or_404(access.shared_depots(request.user), pk=pk)
    portfolio = Portfolio(depot.owner, timezone.localdate(), depot=depot)
    return render(request, "investments/shared_depot.html", {
        "depot": depot,
        "positions": portfolio.positions,
        "totals": portfolio.totals(),
    })


@login_required
@require_safe
def shared_asset(request, pk, asset_id):
    depot = get_object_or_404(access.shared_depots(request.user), pk=pk)
    portfolio = Portfolio(depot.owner, timezone.localdate(), depot=depot)
    position = next((position for position in portfolio.positions if position.asset.pk == asset_id), None)
    if position is None:
        raise Http404
    asset = position.asset
    return render(request, "investments/shared_asset.html", {
        "depot": depot,
        "asset": asset,
        "position": position,
        "chart_history": portfolio.asset_history(asset),
        "valuations": asset.valuations.values("date", "quantity", "value")[:500],
        "transactions": asset.transactions.only("date", "kind", "amount")[:500],
    })


# Anlagen --------------------------------------------------------------
@login_required
@require_http_methods(EDIT_METHODS)
def asset_create(request):
    if not access.depots(request.user).exists():
        messages.info(request, "Lege zuerst ein Depot oder einen Vertrag an.")
        return redirect("investments:account_create")
    initial = {}
    depot = request.GET.get("depot", "")
    if depot.isdigit() and access.depots(request.user).filter(pk=depot).exists():
        initial["account"] = int(depot)
    form = AssetForm(*_data(request), initial=initial, user=request.user)
    return _edit(request, form, title="Anlage hinzufügen", back_url=reverse(OVERVIEW), back_label="Geldanlagen",
                 success="Anlage gespeichert.",
                 redirect_to=lambda asset: reverse("investments:asset_detail", args=[asset.pk]))


@login_required
@require_safe
def asset_detail(request, pk):
    asset = get_object_or_404(access.assets(request.user), pk=pk)
    portfolio = Portfolio(request.user, timezone.localdate())
    position = next(position for position in portfolio.positions if position.asset.pk == asset.pk)
    additional_purchases = list(asset.additional_purchases.all())
    return render(request, "investments/asset_detail.html", {
        "asset": asset, "position": position,
        "chart_history": portfolio.asset_history(asset),
        "chart_entries": chart_entries(position, additional_purchases),
        "market_price_history": list(
            MarketPrice.objects.filter(isin=asset.isin).order_by("date").values("date", "close")
        ) if asset.isin and request.user.username == "rainer" else None,
        "valuations": asset.valuations.all()[:500],
        "transactions": asset.transactions.all()[:500],
        "additional_purchases": additional_purchases,
    })


@login_required
@require_http_methods(EDIT_METHODS)
@transaction.atomic
def asset_edit(request, pk):
    assets = access.assets(request.user)
    if request.method == "POST":
        # Änderungen am Einstandsdatum und an Nachkäufen prüfen dieselbe Anlage.
        assets = assets.select_for_update(of=("self",))
    asset = get_object_or_404(assets, pk=pk)
    form = AssetForm(*_data(request), instance=asset, user=request.user)
    detail = reverse("investments:asset_detail", args=[pk])
    return _edit(request, form, title="Anlage bearbeiten", back_url=detail, back_label=asset.name,
                 success="Anlage gespeichert.", redirect_to=detail,
                 delete_url=reverse("investments:asset_delete", args=[pk]))


@login_required
@require_http_methods(EDIT_METHODS)
@transaction.atomic
def asset_delete(request, pk):
    assets = access.assets(request.user)
    if request.method == "POST":
        assets = assets.select_for_update(of=("self",))
    asset = get_object_or_404(assets, pk=pk)
    return _delete(request, asset, title=f"{asset.name} löschen",
                   description="Die Anlage wird mit allen Stichtagswerten, Buchungen und Nachkäufen gelöscht.",
                   back_url=reverse("investments:asset_detail", args=[pk]), redirect_to=reverse(OVERVIEW),
                   success="Anlage gelöscht.")


# Stichtagswerte und Buchungen -----------------------------------------
def _child_edit(request, queryset, pk, form_class, *, title, success, delete_name):
    obj = get_object_or_404(queryset, pk=pk)
    detail = reverse("investments:asset_detail", args=[obj.asset_id])
    form = form_class(*_data(request)[:1], instance=obj, asset=obj.asset)
    return _edit(request, form, title=title, back_url=detail, back_label=obj.asset.name, success=success,
                 redirect_to=detail, delete_url=reverse(delete_name, args=[pk]))


def _child_create(request, asset, form_class, *, title, success):
    detail = reverse("investments:asset_detail", args=[asset.pk])
    form = form_class(*_data(request)[:1], asset=asset)
    return _edit(request, form, title=title, back_url=detail, back_label=asset.name, success=success,
                 redirect_to=detail)


@login_required
@require_http_methods(EDIT_METHODS)
@transaction.atomic
def additional_purchase_create(request, pk):
    assets = access.assets(request.user)
    if request.method == "POST":
        assets = assets.select_for_update(of=("self",))
    asset = get_object_or_404(assets, pk=pk)
    return _child_create(request, asset, AdditionalPurchaseForm, title="Nachkauf eintragen",
                         success="Nachkauf gespeichert.")


def _lock_purchase_asset(request, pk):
    if request.method == "POST":
        get_object_or_404(
            access.assets(request.user).select_for_update(of=("self",)),
            additional_purchases__pk=pk,
        )


@login_required
@require_http_methods(EDIT_METHODS)
@transaction.atomic
def additional_purchase_edit(request, pk):
    _lock_purchase_asset(request, pk)
    return _child_edit(request, access.additional_purchases(request.user), pk, AdditionalPurchaseForm,
                       title="Nachkauf bearbeiten", success="Nachkauf gespeichert.",
                       delete_name="investments:additional_purchase_delete")


@login_required
@require_http_methods(EDIT_METHODS)
@transaction.atomic
def additional_purchase_delete(request, pk):
    _lock_purchase_asset(request, pk)
    purchase = get_object_or_404(access.additional_purchases(request.user), pk=pk)
    detail = reverse("investments:asset_detail", args=[purchase.asset_id])
    day = f"vom {purchase.date:%d.%m.%Y}" if purchase.date else "mit unbekanntem Datum"
    return _delete(request, purchase, title="Nachkauf löschen",
                   description=f"Der Nachkauf {day} wird entfernt.",
                   back_url=reverse("investments:additional_purchase_edit", args=[pk]),
                   redirect_to=detail, success="Nachkauf gelöscht.")


@login_required
@require_http_methods(EDIT_METHODS)
def valuation_create(request, pk):
    asset = get_object_or_404(access.assets(request.user), pk=pk)
    return _child_create(request, asset, ValuationForm, title="Stichtagswert erfassen", success="Wert gespeichert.")


@login_required
@require_http_methods(EDIT_METHODS)
def valuation_edit(request, pk):
    return _child_edit(request, access.valuations(request.user), pk, ValuationForm, title="Stichtagswert bearbeiten",
                       success="Wert gespeichert.", delete_name="investments:valuation_delete")


@login_required
@require_http_methods(EDIT_METHODS)
def valuation_delete(request, pk):
    valuation = get_object_or_404(access.valuations(request.user), pk=pk)
    detail = reverse("investments:asset_detail", args=[valuation.asset_id])
    return _delete(request, valuation, title="Stichtagswert löschen",
                   description=f"{valuation.asset.name}: {euro(valuation.value)} am {valuation.date:%d.%m.%Y}",
                   back_url=detail, redirect_to=detail, success="Wert gelöscht.")


def _transaction_success(saved):
    return "Buchung gespeichert." if len(saved) == 1 else f"{len(saved)} Buchungen gespeichert."


@login_required
@require_http_methods(EDIT_METHODS)
def transaction_create(request, pk):
    asset = get_object_or_404(access.assets(request.user), pk=pk)
    return _child_create(request, asset, TransactionForm, title="Buchung erfassen", success=_transaction_success)


@login_required
@require_http_methods(EDIT_METHODS)
def transaction_edit(request, pk):
    return _child_edit(request, access.transactions(request.user), pk, TransactionForm, title="Buchung bearbeiten",
                       success="Buchung gespeichert.", delete_name="investments:transaction_delete")


@login_required
@require_http_methods(EDIT_METHODS)
def transaction_delete(request, pk):
    entry = get_object_or_404(access.transactions(request.user), pk=pk)
    detail = reverse("investments:asset_detail", args=[entry.asset_id])
    return _delete(request, entry, title="Buchung löschen",
                   description=f"{entry.get_kind_display()} {euro(entry.amount)} am {entry.date:%d.%m.%Y}",
                   back_url=detail, redirect_to=detail, success="Buchung gelöscht.")


@login_required
@require_http_methods(EDIT_METHODS)
def bulk_valuation(request):
    known_quantities = Valuation.objects.filter(asset=OuterRef("pk"), quantity__isnull=False).order_by("-date", "-pk")
    assets = access.assets(request.user).filter(closed_on__isnull=True, account__closed_on__isnull=True).annotate(
        last_date=Max("valuations__date"), last_quantity=Subquery(known_quantities.values("quantity")[:1]))
    form = BulkValuationForm(request.POST or None, assets=assets)
    if request.method == "POST" and form.is_valid():
        entered = form.entered()
        if not entered:
            form.add_error(None, "Bitte mindestens einen Wert eintragen.")
        else:
            day, source = form.cleaned_data["date"], form.cleaned_data["source"]
            with transaction.atomic():
                for asset, value, quantity in entered:
                    Valuation.objects.update_or_create(asset=asset, date=day,
                                                       defaults={"value": value, "source": source, "quantity": quantity})
            messages.success(request, f"{len(entered)} Stichtagswerte zum {day:%d.%m.%Y} gespeichert.")
            return redirect(OVERVIEW)
    return render(request, "investments/bulk_valuation.html", {"form": form})


# Import ---------------------------------------------------------------
@login_required
@require_http_methods(EDIT_METHODS)
def import_view(request):
    form = ImportForm(*_data(request))
    report = None
    if request.method == "POST" and form.is_valid():
        upload = form.cleaned_data["upload"]
        try:
            source, rows = importer.parse_payload(upload.read(), upload.name)
        except importer.ImportFormatError as error:
            form.add_error("upload", str(error))
        else:
            report = importer.run_import(
                request.user, rows, channel=ImportRun.Channel.WEB, source=source or upload.name[:160],
                overwrite=form.cleaned_data["overwrite"], dry_run=form.cleaned_data["dry_run"],
            )
            if report.saved:
                messages.success(request, "Import gespeichert.")
    runs = access.import_runs(request.user).select_related("token").annotate(
        value_count=Count("valuations", distinct=True), transaction_count=Count("transactions", distinct=True),
    )[:20]
    return render(request, "investments/import.html", {"form": form, "report": report, "runs": runs})


@login_required
@require_POST
def import_undo(request, pk):
    run = get_object_or_404(access.import_runs(request.user), pk=pk)
    removed = importer.undo(run)
    messages.success(request, f"{removed} vom Import neu angelegte Einträge entfernt.")
    return redirect("investments:import")


# Startseite -----------------------------------------------------------
def dashboard_cards(request):
    def total_card():
        portfolio = Portfolio(request.user, timezone.localdate())
        totals = portfolio.totals()
        detail = f"{len([p for p in portfolio.positions if not p.closed])} Anlagen"
        if totals.gain is not None:
            detail += f" · Gewinn {euro(totals.gain)}"
        return {"title": "Geldanlagen gesamt", "value": euro(totals.value) if not portfolio.empty else "Noch keine Werte",
                "detail": detail, "url": reverse(OVERVIEW), "symbol": "€"}

    yield {
        "key": "investments.bulk",
        "type": "action",
        "title": "Stichtagswerte erfassen",
        "description": "Aktuelle Depot- und Vertragswerte für einen Tag eintragen.",
        "url": reverse("investments:bulk_valuation"),
        "art": "investments",
    }
    yield {
        "key": "investments.total",
        "type": "card",
        "title": "Gesamtwert der Geldanlagen auf der Startseite anzeigen",
        "load": total_card,
    }


