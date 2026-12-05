from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from .assisted import import_batch
from .periods import numeric_id, period_url, read_period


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
    period, _ = read_period(request.POST, timezone.localdate())
    return redirect(period_url("purchases:overview", period, page=numeric_id(request.POST.get("seite"))))

