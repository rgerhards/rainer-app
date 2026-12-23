import re

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from .esri import usage_summary
from .models import AppConfiguration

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
        "form": form,
        "configuration": configuration,
        "usage": usage_summary() if configuration.esri_api_key else None,
    })
