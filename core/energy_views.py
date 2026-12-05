from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.views.decorators.http import require_safe

from .electricity import electricity_dashboard, electricity_price_history
from .gas_storage import storage_dashboard


def overview_data(today=None):
    return {
        "gas": storage_dashboard(today),
        "electricity": electricity_dashboard(include_outlook=True),
    }


def dashboard_sections(request):
    yield {"type": "section", "template": "energy/cards.html", "load": overview_data}


@login_required
@require_safe
def overview(request):
    return render(request, "energy/overview.html", {"energy": overview_data()})


@login_required
@require_safe
def price_history(request):
    return render(request, "electricity/price_history.html", {
        **electricity_price_history(),
        "data": electricity_dashboard(),
    })
