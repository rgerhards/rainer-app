from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.module_loading import import_string
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from .home_week import home_week
from .models import DashboardPreferences
from .modules import enabled_modules


def selected_date(request, today):
    try:
        day = date.fromisoformat(request.GET.get("tag", ""))
    except ValueError:
        return today
    return day if 1900 <= day.year <= 2100 else today


def _dashboard_entries(request, modules):
    for module in modules:
        if module.dashboard_provider:
            yield from import_string(module.dashboard_provider)(request)
        if module.key in ("tasks", "lunch"):
            yield {
                "key": module.key + ".new", "type": "action", "art": module.key,
                "title": "Neue Aufgabe" if module.key == "tasks" else "Mittagessen",
                "url": reverse(module.url_name) + ("#neue-aufgabe" if module.key == "tasks" else "#lunch-new"),
            }


def _day_context(request, selected, today, keys):
    result = {}
    if "lunch" in keys:
        from lunch.models import LunchEntry
        result["meal"] = LunchEntry.objects.filter(owner=request.user, date=selected).only("meal").first()
    if "purchases" in keys:
        from purchases.models import Receipt
        result["receipts"] = Receipt.objects.filter(
            owner=request.user, purchase_date=selected, status=Receipt.Status.CONFIRMED,
        ).only("merchant", "total").order_by("receipt_time", "pk")
    if "vacations" in keys:
        from vacations.models import Vacation
        trips = Vacation.objects.filter(source__owner=request.user).exclude(status=Vacation.Status.DUPLICATE)
        trip = trips.filter(
            Q(start_date=selected) | Q(start_date__lte=selected, end_date__gte=selected)
        ).order_by("-start_date", "-pk").first()
        title = "Reise an diesem Tag"
        if not trip and selected == today:
            trip = trips.filter(pk=request.session.get("home_trip")).first()
            title = "Zuletzt geöffnet"
            if not trip:
                trip = trips.filter(start_date__lte=today).order_by("-start_date").first()
                title = "Letzte Reise"
        if trip:
            result.update(trip=trip, trip_title=title, cover=trip.photos.order_by(
                "-is_cover", "slot").values_list("pk", flat=True).first())
    return result


@login_required
@never_cache
@require_safe
def dashboard(request):
    modules = enabled_modules()
    entries = list(_dashboard_entries(request, modules))
    options = [entry for entry in entries if entry["type"] != "section"]
    today = timezone.localdate()
    preferences = DashboardPreferences.objects.filter(owner=request.user).first()
    keys = {module.key for module in modules}
    pinned_keys = preferences.pinned_modules if preferences else [module.key for module in modules]
    selected_options = list(preferences.visible_options) if preferences else [
        option["key"] for option in options if option.get("enabled_by_default")
    ]
    compact = "home.compact" in selected_options
    # Existing profiles keep their chosen cards and receive the new defaults once.
    if "home.configured" not in selected_options:
        selected_options.extend(["tasks.new", "lunch.new", "purchases.amount"])
    active = keys.intersection(pinned_keys) if compact else keys
    selected = today if compact else selected_date(request, today)
    actions = [option for option in options if option["type"] == "action"
               and option["key"] in selected_options and option["key"].split(".")[0] in active]
    actions.sort(key=lambda action: action["key"] != "tasks.new")
    return render(request, "dashboard.html", {
        "compact": compact, "active": active, "selected": selected, "installed": keys,
        "week": None if compact else home_week(request, today, selected, keys, pending="health" in keys),
        **_day_context(request, selected, today, active),
        "pinned_modules": [module for module in modules if module.key in pinned_keys],
        "pinned_keys": pinned_keys,
        "options": options,
        "actions": actions,
        "cards": [
            option["load"]() for option in options
            if not compact and option["type"] == "card" and option["key"] in selected_options
        ],
        "sections": [
            {"template": entry["template"], "data": entry["load"](today)}
            for entry in entries if not compact and entry["type"] == "section"
            and not (entry["template"] == "energy/home.html" and "home.hide_energy" in selected_options)
        ],
        "selected_options": selected_options,
        "today": today,
    })


@login_required
@require_POST
def dashboard_settings(request):
    modules = enabled_modules()
    allowed_modules = {module.key for module in modules}
    allowed_options = {
        entry["key"] for entry in _dashboard_entries(request, modules) if entry["type"] != "section"
    }
    options = [key for key in request.POST.getlist("options") if key in allowed_options]
    if request.POST.get("layout") in ("compact", "full"):
        options.append("home.configured")
        if request.POST["layout"] == "compact":
            options.append("home.compact")
        if "energy" in allowed_modules and "energy" not in request.POST:
            options.append("home.hide_energy")
    DashboardPreferences.objects.update_or_create(owner=request.user, defaults={
        "pinned_modules": [key for key in request.POST.getlist("modules") if key in allowed_modules],
        "visible_options": options,
    })
    messages.success(request, "Startseite gespeichert.")
    return redirect("home")


@login_required
@never_cache
@require_safe
def week_preview(request):
    # The offline home page must never contain data from the private health archive.
    today = timezone.localdate()
    keys = {module.key for module in enabled_modules()}
    week = home_week(request, today, selected_date(request, today), keys)
    response = render(request, "core/home_week.html", {"week": week})
    response["X-Rainer-Week-Preview"] = "1"
    return response
