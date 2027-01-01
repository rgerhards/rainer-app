import json

from django import forms
from django.apps import apps
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from .ev_models import ChargingSite, DrivePlan
from .ev_routing import MAX_PLAN_BYTES, PlanningError, plan


ALTERNATIVE_SLOTS = (1, 2)
STALE_MAIN = "Die Hauptroute wurde geändert. Bitte lade die Seite neu und versuche es erneut."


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


class AlternativeForm(forms.Form):
    via = forms.CharField(label="Zwischenort", max_length=100, widget=forms.TextInput(attrs={
        "placeholder": "Ort, PLZ oder Breite,Länge", "autocomplete": "off",
        "aria-describedby": "ev-alternative-help",
    }))


@transaction.atomic
@sensitive_variables()
def store_alternative(plans, created, slot, alternative):
    saved = plans.select_for_update().first()
    if not saved or saved.payload.get("created_at") != created:
        raise PlanningError(STALE_MAIN)
    payload = saved.payload
    alternatives = [item for item in payload.get("alternatives", []) if item["slot"] != slot]
    if alternative is not None:
        if any(alternative["route"] == item["route"] for item in (payload, *alternatives)):
            raise PlanningError("Über diesen Zwischenort ergibt sich dieselbe Strecke. Bitte einen anderen Ort wählen.")
        alternatives.append({**alternative, "slot": slot})
    if alternatives:
        payload["alternatives"] = sorted(alternatives, key=lambda item: item["slot"])
    else:
        payload.pop("alternatives", None)
    if len(json.dumps(payload, allow_nan=False)) > MAX_PLAN_BYTES:
        raise PlanningError("Die gespeicherten Routen sind zusammen zu groß. Bitte eine kürzere Etappe wählen.")
    saved.save(update_fields=["payload", "updated_at"])


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
@sensitive_post_parameters()
@sensitive_variables()
def planner(request):
    saved = DrivePlan.objects.filter(owner=request.account)
    action = request.POST.get("action", "main") if request.method == "POST" else None
    if action == "delete":
        saved.delete()
        return redirect("timeline:ev")
    payload = saved.values_list("payload", flat=True).first()
    form = RouteForm(request.POST if action == "main" else None, initial=payload or {})
    if form.is_valid():
        try:
            new_plan = plan(form.cleaned_data["start"], form.cleaned_data["end"])
        except PlanningError as error:
            form.add_error(None, str(error))
        else:
            DrivePlan.objects.update_or_create(owner=request.account, defaults={"payload": new_plan, "motorway_access": {}})
            return redirect("timeline:ev")
    alternatives = []
    alternative_error = ""
    if payload and payload.get("created_at"):
        stored = {item["slot"]: item for item in payload.get("alternatives", [])}
        for slot in ALTERNATIVE_SLOTS:
            current = stored.get(slot)
            calculate = action == f"alternative-{slot}"
            remove = action == f"remove-alternative-{slot}"
            alternative_form = AlternativeForm(
                request.POST if calculate else None, prefix=f"alternative-{slot}", initial=current,
            )
            if remove or (calculate and alternative_form.is_valid()):
                created = request.POST.get("created")
                try:
                    if created != payload["created_at"]:
                        raise PlanningError(STALE_MAIN)
                    result = None if remove else plan(
                        payload["start"], payload["end"], via=alternative_form.cleaned_data["via"],
                        provider=payload.get("router", "osrm"),
                    )
                    store_alternative(saved, created, slot, result)
                except PlanningError as error:
                    if calculate:
                        alternative_form.add_error(None, str(error))
                    else:
                        alternative_error = str(error)
                else:
                    return redirect("timeline:ev")
            alternatives.append({
                "form": alternative_form, "slot": slot, "plan": current,
                "km": current["distance_m"] / 1000 if current else None,
                "minutes": round(current["duration_s"] / 60) if current else None,
            })
    elif action and action.startswith(("alternative-", "remove-alternative-")):
        alternative_error = "Bitte zuerst eine Hauptroute speichern."
    preview = [{"slot": item["slot"], "route": item["route"]} for item in
               (payload or {}).get("alternatives", [])]
    if preview:
        payload = {key: value for key, value in payload.items() if key != "alternatives"}
    if payload and apps.is_installed("lunch"):
        from lunch.cards import annotate_stops
        annotate_stops(request.account, payload["stops"])
    return render(request, "timeline/ev.html", {
        "form": form, "plan": payload, "routing_enabled": bool(
            settings.VALHALLA_URL if settings.EV_ROUTER == "valhalla" else settings.OSRM_URL
        ),
        "alternatives": alternatives, "alternative_preview": preview, "alternative_error": alternative_error,
        "data_date": ChargingSite.objects.values_list("data_date", flat=True).first(),
    })
