from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.module_loading import import_string
from django.views.decorators.http import require_POST, require_safe

from .electricity import electricity_dashboard, electricity_price_history
from .gas_storage import storage_dashboard
from .models import DashboardPreferences
from .modules import enabled_modules


def _dashboard_entries(request, modules):
    for module in modules:
        if module.dashboard_provider:
            yield from import_string(module.dashboard_provider)(request)


@login_required
@require_safe
def dashboard(request):
    modules = enabled_modules()
    entries = list(_dashboard_entries(request, modules))
    options = [entry for entry in entries if entry["type"] != "section"]
    today = timezone.localdate()
    preferences = DashboardPreferences.objects.filter(owner=request.user).first()
    pinned_keys = preferences.pinned_modules if preferences else [module.key for module in modules]
    selected_options = preferences.visible_options if preferences else [
        option["key"] for option in options if option.get("enabled_by_default")
    ]
    return render(request, "dashboard.html", {
        "pinned_modules": [module for module in modules if module.key in pinned_keys],
        "pinned_keys": pinned_keys,
        "options": options,
        "actions": [
            option for option in options
            if option["type"] == "action" and option["key"] in selected_options
        ],
        "cards": [
            option["load"]() for option in options
            if option["type"] == "card" and option["key"] in selected_options
        ],
        "sections": [
            {"template": entry["template"], "data": entry["load"](today)}
            for entry in entries if entry["type"] == "section"
        ] + [
            {"template": "gas_storage/dashboard.html", "data": storage_dashboard(today)},
            {"template": "electricity/dashboard.html", "data": electricity_dashboard()},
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
    DashboardPreferences.objects.update_or_create(owner=request.user, defaults={
        "pinned_modules": [key for key in request.POST.getlist("modules") if key in allowed_modules],
        "visible_options": [key for key in request.POST.getlist("options") if key in allowed_options],
    })
    messages.success(request, "Startseite gespeichert.")
    return redirect("home")


@login_required
@require_safe
def price_history(request):
    return render(request, "electricity/price_history.html", {
        **electricity_price_history(),
        "data": electricity_dashboard(),
    })

