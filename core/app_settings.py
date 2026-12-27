import re

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts.models import Account

from .esri import usage_summary
from .models import AppConfiguration
from .modules import active_modules, enabled_modules

API_KEY = re.compile(r"[A-Za-z0-9._-]+")


class AppSettingsForm(forms.Form):
    esri_api_key = forms.CharField(
        label="Esri-API-Schlüssel", required=False, max_length=1024, strip=True,
        widget=forms.TextInput(attrs={"autocomplete": "off", "spellcheck": "false", "autocapitalize": "off"}),
        help_text="Leer lassen, um statt Esri das freie Sentinel-2-Satellitenbild von EOX zu verwenden.",
    )
    esri_expires_on = forms.DateField(
        label="Ablaufdatum des Esri-Schlüssels", required=False,
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )

    def clean_esri_api_key(self):
        key = self.cleaned_data["esri_api_key"]
        if key and not API_KEY.fullmatch(key):
            raise forms.ValidationError("Der Schlüssel darf nur Buchstaben, Ziffern, Punkt, Binde- und Unterstrich enthalten.")
        return key


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
def app_settings(request):
    personal = {"catalog": enabled_modules(), "outgoing": outgoing(request.user)}
    if not request.account.manages_installation:
        if request.method == "POST":
            return HttpResponseForbidden()
        return render(request, "core/app_settings.html", personal)
    configuration = AppConfiguration.current()
    form = AppSettingsForm(
        request.POST if request.method == "POST" else None,
        initial={
            "esri_api_key": configuration.esri_api_key,
            "esri_expires_on": configuration.esri_expires_on,
        },
    )
    if request.method == "POST" and form.is_valid():
        key = form.cleaned_data["esri_api_key"]
        expires_on = form.cleaned_data["esri_expires_on"]
        if not key or (key != configuration.esri_api_key and expires_on == configuration.esri_expires_on):
            expires_on = None
        configuration.esri_api_key = key
        configuration.esri_expires_on = expires_on
        configuration.save()
        messages.success(request, "Einstellungen gespeichert.")
        return redirect("app_settings")
    return render(request, "core/app_settings.html", {
        **personal,
        "form": form,
        "configuration": configuration,
        "usage": usage_summary() if configuration.esri_api_key else None,
    })


@login_required
@require_POST
@transaction.atomic
def save_modules(request):
    account = Account.objects.select_for_update().get(pk=request.account.pk)
    if request.POST.get("revision") != str(account.module_revision):
        messages.error(request, "Die Auswahl wurde inzwischen geändert. Bitte prüfe die aktuellen Module.")
        return redirect("app_settings")
    installed = {module.key for module in enabled_modules()}
    chosen = set(request.POST.getlist("modules"))
    if not chosen <= installed:
        return HttpResponseBadRequest("Unbekanntes Modul.")
    account.module_keys = sorted(chosen | (set(account.module_keys) - installed))
    account.module_revision += 1
    account.save(update_fields=["module_keys", "module_revision"])
    request.account = account
    messages.success(request, "Deine Module wurden gespeichert.")
    return redirect("app_settings")


def outgoing(user):
    installed = {module.key for module in enabled_modules()}
    result = {}
    if "investments" in installed:
        from investments.models import DepotShare
        result["depots"] = DepotShare.objects.filter(depot__owner=user).select_related(
            "depot", "recipient",
        ).order_by("depot__name", "recipient__username")
    if "vacations" in installed:
        from vacations.location_access import outgoing_location_shares
        from vacations.sharing import outgoing_comment_shares, outgoing_shares
        result.update(trips=outgoing_shares(user), comments=outgoing_comment_shares(user),
                      locations=outgoing_location_shares(user))
    return result


@login_required
@require_safe
def sharing_settings(request):
    active = {module.key for module in active_modules(request.user)}
    incoming = {}
    if "investments" in active:
        from investments.access import shared_depots
        incoming["depots"] = shared_depots(request.user)
    if "vacations" in active:
        from vacations.models import VacationShare
        from vacations.sharing import incoming_personal_shares
        incoming.update(incoming_personal_shares(request.user))
        incoming["trips"] = VacationShare.objects.filter(recipient=request.user).select_related(
            "vacation__source__owner",
        ).order_by("vacation__destination")
    return render(request, "core/sharing.html", {"outgoing": outgoing(request.user), "incoming": incoming})
