from datetime import date

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_safe

from .google import Error, HealthError
from .models import Vaccination


class VaccinationForm(forms.Form):
    day = forms.DateField(label="Impfdatum", widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))
    target = forms.CharField(label="Impfung gegen", max_length=200, help_text="Zum Beispiel Tetanus oder Masern, Mumps, Röteln")
    vaccine = forms.CharField(label="Impfstoff", max_length=160, required=False)
    batch = forms.CharField(label="Chargennummer", max_length=100, required=False)
    practice = forms.CharField(label="Praxis oder Impfstelle", max_length=200, required=False)
    note = forms.CharField(label="Notiz", max_length=2000, required=False, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["day"].widget.attrs["max"] = timezone.localdate().isoformat()

    def clean_day(self):
        day = self.cleaned_data["day"]
        if day > timezone.localdate():
            raise forms.ValidationError("Das Impfdatum darf nicht in der Zukunft liegen.")
        return day


@sensitive_variables()
def entry(record):
    details = record.get_details()
    if not details.get("target"):
        raise HealthError(Error.CONFIG)
    try:
        day = date.fromisoformat(details["day"])
    except (KeyError, ValueError):
        raise HealthError(Error.CONFIG) from None
    return {**details, "day": day, "pk": record.pk}


def unavailable(request):
    messages.error(request, "Die Impfdaten können gerade nicht gelesen werden.")
    return redirect("health:overview")


@login_required
@require_safe
@sensitive_variables()
def overview(request):
    try:
        entries = [entry(record) for record in Vaccination.objects.filter(owner=request.user)]
    except HealthError:
        return unavailable(request)
    entries.sort(key=lambda item: (item["day"], item["pk"]), reverse=True)
    return render(request, "health/vaccinations.html", {"entries": entries})


@login_required
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
@sensitive_variables()
def edit(request, pk=None):
    record = Vaccination(owner=request.user)
    initial = {}
    if pk is not None:
        record = get_object_or_404(Vaccination, owner=request.user, pk=pk)
        try:
            initial = entry(record)
        except HealthError:
            return unavailable(request)
    form = VaccinationForm(request.POST if request.method == "POST" else None, initial=initial)
    if form.is_valid():
        try:
            record.set_details({**form.cleaned_data, "day": form.cleaned_data["day"].isoformat()})
        except HealthError:
            form.add_error(None, "Die Impfung konnte nicht verschlüsselt und gespeichert werden.")
        else:
            record.save()
            messages.success(request, "Impfung gespeichert.")
            return redirect("health:vaccinations")
    return render(request, "health/vaccination_form.html", {"form": form, "pk": pk})


@login_required
@require_http_methods(["GET", "POST"])
@sensitive_variables()
def remove(request, pk):
    record = get_object_or_404(Vaccination, owner=request.user, pk=pk)
    if request.method == "POST":
        record.delete()
        messages.success(request, "Impfung gelöscht.")
        return redirect("health:vaccinations")
    try:
        details = entry(record)
    except HealthError:
        return unavailable(request)
    return render(request, "health/vaccination_form.html", {"remove": details})
