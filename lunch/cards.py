"""Personal charging preferences. A roaming contract cannot be inferred from a plug."""
from django import forms
from django.apps import apps
from django.db import transaction
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .models import ChargingPreferences


def _label(operator):
    name = operator.strip().casefold()
    return {"ewe go gmbh": "ewe go", "ionity gmbh": "ionity"}.get(name, name)


def _values(text):
    return [v.strip() for v in text.splitlines() if v.strip()]


def _matches(rules, stop):
    label = _label(stop["operator"])
    site = stop.get("name", "").strip().casefold()
    for entry in rules:
        network, _, place = entry.partition("@")
        if _label(network) == label and (not place.strip() or place.strip().casefold() == site):
            return True
    return False


def _station(stop):
    return stop["operator"] + " @ " + stop.get("name", "")


def annotate_stops(account, stops):
    prefs = ChargingPreferences.objects.filter(account=account).first()
    networks = prefs.networks if prefs else []
    cards = list(prefs.cards) if prefs else []
    if not any(c["name"].casefold() == "ewe go" for c in cards):
        cards.append({"name": "EWE Go", "yes": [], "no": []})
    for stop in stops:
        stop.update(cards=[], excluded_cards=[], unknown_cards=[], ewe_go=False, ewe_source="",
                    preferred=_matches(networks, stop))
        for card in cards:
            name = card["name"]
            ewe = name.casefold() == "ewe go"
            own = ewe and _label(stop["operator"]) == "ewe go"
            if ewe:
                stop["ewe_override"] = ("no" if _station(stop) in card["no"] else
                                        "yes" if _station(stop) in card["yes"] else "")
            if _matches(card["no"], stop):
                stop["excluded_cards"].append(name)
            elif own or _matches(card["yes"], stop):
                stop["cards"].append(name)
                if card.get("preferred"):
                    stop["preferred"] = True
                if ewe:
                    stop.update(ewe_go=True, ewe_source="EWE Go · eigenes Netz" if own else "Eigene Angabe")
            else:
                stop["unknown_cards"].append(name)


@login_required
@never_cache
@require_http_methods(["POST"])
@transaction.atomic
def confirm_ewe(request):
    """Only accept locations from this account's current plan, never arbitrary operator labels."""
    if not apps.is_installed("timeline"):
        return JsonResponse({"error": "unavailable"}, status=404)
    from timeline.ev_models import DrivePlan
    plan = DrivePlan.objects.select_for_update().filter(owner=request.account).first()
    choice = request.POST.get("choice")
    index = request.POST.get("index", "")
    if (not plan or plan.payload.get("created_at") != request.POST.get("created")
            or choice not in ("yes", "no", "") or not index.isascii() or not index.isdigit()
            or len(index) > 5 or int(index) >= len(plan.payload["stops"])):
        return JsonResponse({"error": "stale"}, status=409)
    stop = plan.payload["stops"][int(index)]
    if not stop.get("name") or any(c in _station(stop) for c in "\n\r"):
        return JsonResponse({"error": "invalid"}, status=400)
    prefs, _ = ChargingPreferences.objects.select_for_update().get_or_create(account=request.account)
    card = next((c for c in prefs.cards if c["name"].casefold() == "ewe go"), None)
    if card is None:
        if len(prefs.cards) >= 12:
            return JsonResponse({"error": "limit"}, status=400)
        card = {"name": "EWE Go", "preferred": False, "yes": [], "no": []}
        prefs.cards.append(card)
    station = _station(stop)
    for key in ("yes", "no"):
        card[key] = [s for s in card[key] if s != station]
        if choice == key:
            card[key].append(station)
        if len("\n".join(card[key])) > 2000:
            return JsonResponse({"error": "limit"}, status=400)
    prefs.save(update_fields=["cards"])
    annotate_stops(request.account, [stop])
    return JsonResponse({key: stop[key] for key in (
        "cards", "excluded_cards", "unknown_cards", "ewe_source", "ewe_go", "preferred", "ewe_override",
    )})


class CardForm(forms.Form):
    name = forms.CharField(label="Name der Ladekarte", max_length=60)
    preferred = forms.BooleanField(label="Karte bevorzugen", required=False)
    yes = forms.CharField(label="Bestätigte Betreiber oder Stationen", required=False, max_length=2000,
                          widget=forms.Textarea(attrs={"rows": 2}))
    no = forms.CharField(label="Ausgeschlossen", required=False, max_length=2000,
                         widget=forms.Textarea(attrs={"rows": 2}))


class Cards(forms.BaseFormSet):
    def clean(self):
        if any(self.errors):
            return
        names = set()
        for row in self.cleaned_data:
            if row and not row.get("DELETE"):
                name = row["name"].casefold()
                if name in names:
                    raise forms.ValidationError("Jede Ladekarte bitte nur einmal eintragen.")
                names.add(name)


CardSet = forms.formset_factory(CardForm, formset=Cards, can_delete=True, extra=1, max_num=12,
                                validate_max=True, absolute_max=15)


class Networks(forms.Form):
    ewe = forms.BooleanField(label="EWE Go", required=False)
    ionity = forms.BooleanField(label="IONITY", required=False)
    networks = forms.CharField(label="Weitere Betreiber, je eine Zeile", required=False, max_length=1000,
                               widget=forms.Textarea(attrs={"rows": 2}))


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def preferences(request):
    prefs = ChargingPreferences.objects.filter(account=request.account).first()
    networks = prefs.networks if prefs else []
    initial = {"ewe": "EWE Go" in networks, "ionity": "IONITY" in networks,
               "networks": "\n".join(n for n in networks if n not in ("EWE Go", "IONITY"))}
    rows = [{"name": c["name"], "preferred": c["preferred"], "yes": "\n".join(c["yes"]),
             "no": "\n".join(c["no"])} for c in prefs.cards] if prefs else [{"name": "EWE Go"}]
    data = request.POST if request.method == "POST" else None
    form = Networks(data, initial=initial)
    cards = CardSet(data, initial=rows)
    if request.method == "POST" and form.is_valid() and cards.is_valid():
        values = form.cleaned_data
        operators = [name for key, name in (("ewe", "EWE Go"), ("ionity", "IONITY")) if values[key]]
        operators.extend(_values(values["networks"]))
        entries = [{"name": c["name"], "preferred": c["preferred"], "yes": _values(c["yes"]),
                    "no": _values(c["no"])} for c in cards.cleaned_data if c and not c.get("DELETE")]
        ChargingPreferences.objects.update_or_create(account=request.account, defaults={
            "networks": operators, "cards": entries,
        })
        return redirect(request.path + "?gespeichert=1")
    return render(request, "lunch/cards.html", {"form": form, "cards": cards})
