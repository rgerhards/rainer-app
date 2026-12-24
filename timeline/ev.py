from django import forms
from django.apps import apps
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from .ev_models import ChargingSite, DrivePlan
from .ev_routing import PlanningError, plan


class RouteForm(forms.Form):
    start = forms.CharField(label="Start", max_length=100)
    end = forms.CharField(label="Ziel", max_length=100)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.update({
                "placeholder": "Ort, PLZ oder Breite,Länge",
                "autocomplete": "off", "aria-describedby": "ev-help",
            })


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
@sensitive_post_parameters()
@sensitive_variables()
def planner(request):
    saved = DrivePlan.objects.filter(owner=request.account)
    if request.method == "POST" and request.POST.get("action") == "delete":
        saved.delete()
        return redirect("timeline:ev")
    payload = saved.values_list("payload", flat=True).first()
    form = RouteForm(request.POST if request.method == "POST" else None, initial=payload or {})
    if form.is_valid():
        try:
            new_plan = plan(form.cleaned_data["start"], form.cleaned_data["end"])
        except PlanningError as error:
            form.add_error(None, str(error))
        else:
            DrivePlan.objects.update_or_create(owner=request.account, defaults={"payload": new_plan, "motorway_access": {}})
            return redirect("timeline:ev")
    if payload and apps.is_installed("lunch"):
        from lunch.cards import annotate_stops
        annotate_stops(request.account, payload["stops"])
    return render(request, "timeline/ev.html", {
        "form": form, "plan": payload, "routing_enabled": bool(settings.OSRM_URL),
        "data_date": ChargingSite.objects.values_list("data_date", flat=True).first(),
    })
