from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from django.views.decorators.http import require_POST

from .assisted import import_batch
from .views import _month, _month_key, _overview_url


@login_required
@require_POST
def upload(request):
    source = request.FILES.get("datei")
    if source is None:
        messages.error(request, "Bitte wähle eine Chat-Importdatei aus.")
    else:
        try:
            result = import_batch(request.user, source)
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, result.summary())
    return redirect(_overview_url(_month_key(_month(request.POST.get("monat")))))

