from datetime import datetime

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from .google import HealthError
from .models import JournalEntry


class JournalForm(forms.Form):
    at = forms.DateTimeField(
        label="Datum und Uhrzeit",
        widget=forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}),
        help_text="Ortszeit in Berlin. Du kannst auch einen früheren Zeitpunkt eintragen.",
    )
    note = forms.CharField(
        label="Wie geht es dir?", max_length=4000,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Zum Beispiel: Seit heute Morgen Halsschmerzen."}),
    )

    def clean_at(self):
        at = self.cleaned_data["at"]
        if at > timezone.now():
            raise forms.ValidationError("Der Zeitpunkt darf nicht in der Zukunft liegen.")
        return at


@sensitive_variables()
def unpack(record):
    details = record.get_details()
    at = datetime.fromisoformat(details["at"])
    if timezone.is_naive(at):
        raise ValueError
    return {"pk": record.pk, "at": timezone.localtime(at), "note": details["note"]}


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
@sensitive_variables()
def journal(request, pk=None):
    records = JournalEntry.objects.filter(owner=request.user)
    record = get_object_or_404(records, pk=pk) if pk is not None else JournalEntry(owner=request.user)
    try:
        initial = unpack(record) if pk is not None else {"at": timezone.localtime()}
    except (HealthError, KeyError, ValueError):
        messages.error(request, "Der Eintrag kann gerade nicht gelesen werden.")
        return redirect("health:journal")
    form = JournalForm(request.POST if request.method == "POST" else None, initial=initial)
    if form.is_valid():
        try:
            record.set_details({"at": form.cleaned_data["at"].isoformat(), "note": form.cleaned_data["note"]})
        except HealthError:
            form.add_error(None, "Der Eintrag kann gerade nicht verschlüsselt werden.")
        else:
            record.save()
            messages.success(request, "Tagebucheintrag gespeichert.")
            return redirect("health:journal")

    entries = []
    if pk is None:
        unreadable = False
        for item in records:
            try:
                entries.append(unpack(item))
            except (HealthError, KeyError, ValueError):
                unreadable = True
        if unreadable:
            messages.error(request, "Einige Einträge können gerade nicht gelesen werden.")
        entries.sort(key=lambda item: (item["at"], item["pk"]), reverse=True)
    return render(request, "health/journal.html", {
        "form": form, "editing": pk, "page": Paginator(entries, 30).get_page(request.GET.get("seite")),
    })


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@sensitive_variables()
def remove(request, pk):
    record = get_object_or_404(JournalEntry, owner=request.user, pk=pk)
    if request.method == "POST":
        record.delete()
        messages.success(request, "Tagebucheintrag gelöscht.")
        return redirect("health:journal")
    try:
        item = unpack(record)
    except (HealthError, KeyError, ValueError):
        messages.error(request, "Der Eintrag kann gerade nicht gelesen werden.")
        return redirect("health:journal")
    return render(request, "health/journal.html", {"removing": item})
