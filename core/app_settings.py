import re

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from .models import AppConfiguration

API_KEY = re.compile(r"[A-Za-z0-9._-]+")


class AppSettingsForm(forms.Form):
    esri_api_key = forms.CharField(
        label="Esri-API-Schlüssel", required=False, max_length=1024, strip=True,
        widget=forms.TextInput(attrs={"autocomplete": "off", "spellcheck": "false", "autocapitalize": "off"}),
        help_text="Leer lassen, um statt Esri das freie Sentinel-2-Satellitenbild von EOX zu verwenden.",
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
        initial={"esri_api_key": configuration.esri_api_key},
    )
    if request.method == "POST" and form.is_valid():
        configuration.esri_api_key = form.cleaned_data["esri_api_key"]
        configuration.save()
        messages.success(request, "Einstellungen gespeichert.")
        return redirect("app_settings")
    return render(request, "core/app_settings.html", {"form": form, "configuration": configuration})
