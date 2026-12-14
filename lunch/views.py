from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .forms import LunchEntryForm
from .history import repeated_meals
from .mobile import lock_active_account
from .models import Dish, LunchEntry


HISTORY_FILTERS = {
    "alle": "Alle Einträge",
    "lange-nicht": "Lange nicht mehr gehabt",
    "wochenende": "Häufig am Wochenende",
    "werktage": "Häufig unter der Woche",
}
DISH_SAVED_MESSAGE = "Mittagessen gespeichert. Das Gericht ist jetzt in „Meine Gerichte“ zu finden."


def _render_overview(request, form):
    entries = LunchEntry.objects.filter(owner=request.user)
    active_filter = request.GET.get("ansicht", "alle")
    if active_filter not in HISTORY_FILTERS:
        active_filter = "alle"
    if active_filter == "alle":
        history = entries.defer("photo").annotate(
            has_photo=Q(photo__isnull=False),
            has_dish_photo=Q(dish__owner=request.user, dish__photo__isnull=False),
        )
    else:
        history = repeated_meals(entries, active_filter)
    return render(request, "lunch/overview.html", {
        "form": form,
        "today_entry": entries.filter(date=form.today).only("pk").first(),
        "page": Paginator(history, 30).get_page(request.GET.get("seite")),
        "filters": HISTORY_FILTERS,
        "active_filter": active_filter,
    })


@login_required
@require_safe
def overview(request):
    form = LunchEntryForm(instance=LunchEntry(owner=request.user))
    form.initial["date"] = form.today
    dish_id = request.GET.get("gericht", "")
    if dish_id.isascii() and dish_id.isdigit() and len(dish_id) < 19:
        dish = Dish.objects.filter(owner=request.user, pk=dish_id).only("name").first()
        if dish:
            form.initial["meal"] = dish.name
    return _render_overview(request, form)


@login_required
@require_POST
@transaction.atomic
def create(request):
    _lock_owner(request)
    form = LunchEntryForm(request.POST, request.FILES, instance=LunchEntry(owner=request.user))
    save_dish = request.POST.get("save_dish") == "1"
    if form.save_if_valid(save_dish=save_dish):
        messages.success(request, DISH_SAVED_MESSAGE if save_dish else "Mittagessen gespeichert.")
        return redirect("lunch:overview")
    return _render_overview(request, form)


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@transaction.atomic
def edit(request, pk):
    submitted = request.method == "POST"
    if submitted:
        _lock_owner(request)
    entry = get_object_or_404(LunchEntry, pk=pk, owner=request.user)
    form = LunchEntryForm(request.POST if submitted else None, request.FILES if submitted else None, instance=entry)
    save_dish = request.POST.get("save_dish") == "1"
    if submitted and form.save_if_valid(save_dish=save_dish):
        messages.success(request, DISH_SAVED_MESSAGE if save_dish else "Eintrag aktualisiert.")
        return redirect("lunch:overview")
    return render(request, "lunch/edit.html", {"form": form})


def _lock_owner(request):
    account = lock_active_account(request.account.pk)
    if account is None or account.epoch != request.account.epoch:
        raise PermissionDenied


@login_required
@require_safe
@never_cache
def photo(request, pk):
    entry = get_object_or_404(
        LunchEntry.objects.only("photo"), owner=request.user, pk=pk, photo__isnull=False,
    )
    return HttpResponse(bytes(entry.photo), content_type="image/jpeg")


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@transaction.atomic
def delete(request, pk):
    submitted = request.method == "POST"
    if submitted:
        _lock_owner(request)
    entry = get_object_or_404(LunchEntry.objects.defer("photo"), pk=pk, owner=request.user)
    if submitted and request.POST.get("version") == str(entry.version):
        entry.delete()
        messages.success(request, "Eintrag gelöscht.")
        return redirect("lunch:overview")
    return render(
        request, "lunch/delete.html", {"entry": entry, "conflict": submitted}, status=409 if submitted else 200,
    )
