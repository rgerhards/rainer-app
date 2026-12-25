from django import forms
from django.apps import apps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_safe

from .wifi_forms import RevisionForm


@login_required
@require_safe
@never_cache
@sensitive_variables()
def vehicle_list(request):
    if not apps.is_installed("lunch"):
        raise Http404
    from lunch.vehicles import read_vehicles

    _, rows = read_vehicles(request.account)
    return render(request, "timeline/vehicle_list.html", {
        "title": "Eigene Fahrzeuge",
        "vehicles": sorted(rows, key=lambda row: row["name"].casefold()),
    })


def _conflict(request):
    return render(request, "timeline/vehicle_form.html", {
        "title": "Fahrzeuge wurden zwischenzeitlich geändert",
        "conflict": True,
    }, status=409)


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
@sensitive_post_parameters()
@sensitive_variables()
def vehicle_form(request, tag=None, delete=False):
    if not apps.is_installed("lunch"):
        raise Http404
    from lunch.mobile import lock_active_account
    from lunch.vehicles import MAX_NAME_LENGTH, MAX_VEHICLES, TAG_PATTERN, read_vehicles, replace_vehicles, validate_name

    revision, rows = read_vehicles(request.account)
    vehicle = next((row for row in rows if row["tag"] == tag), None)
    if tag is not None and vehicle is None:
        if request.method == "POST" and request.POST.get("revision") != str(revision):
            return _conflict(request)
        raise Http404

    data = request.POST if request.method == "POST" else None
    form = RevisionForm(data, initial={"revision": revision, **(vehicle or {})})
    if not delete:
        form.fields["name"] = forms.CharField(label="Bezeichnung", max_length=MAX_NAME_LENGTH)
    if tag is None:
        form.fields["tag"] = forms.RegexField(
            regex=rf"^{TAG_PATTERN}$", min_length=16, max_length=16, label="Bluetooth-Kennung",
            help_text="Die App zeigt die 16-stellige Kennung unter Eigene Fahrzeuge an.",
            error_messages={"invalid": "Gib eine Kennung mit 16 Kleinbuchstaben (a–f) oder Ziffern ein."},
            widget=forms.TextInput(attrs={"autocomplete": "off", "spellcheck": "false"}),
        )

    if form.is_valid():
        if form.cleaned_data["revision"] != revision:
            return _conflict(request)
        if delete:
            updated = [row for row in rows if row["tag"] != tag]
        else:
            name = form.cleaned_data["name"]
            try:
                validate_name(name)
            except ValueError:
                form.add_error("name", "Die Bezeichnung enthält ungültige Zeichen oder ist zu lang.")
            new_tag = tag or form.cleaned_data["tag"]
            if tag is None and len(rows) >= MAX_VEHICLES:
                form.add_error(None, f"Du kannst bis zu {MAX_VEHICLES} Fahrzeuge hinterlegen.")
            if tag is None and any(row["tag"] == new_tag for row in rows):
                form.add_error("tag", "Für diese Kennung gibt es bereits ein Fahrzeug.")
            updated = [row for row in rows if row["tag"] != new_tag] + [{"tag": new_tag, "name": name}]
        if not form.errors:
            with transaction.atomic():
                account = lock_active_account(request.account.pk)
                if account is None or account.epoch != request.account.epoch:
                    raise PermissionDenied
                _, _, conflict = replace_vehicles(account, revision, updated)
            if conflict:
                return _conflict(request)
            messages.success(request, "Fahrzeug gelöscht." if delete else "Fahrzeug gespeichert.")
            return redirect("timeline:vehicles")

    return render(request, "timeline/vehicle_form.html", {
        "form": form,
        "vehicle": vehicle,
        "delete": delete,
        "title": "Fahrzeug löschen" if delete else "Fahrzeug bearbeiten" if vehicle else "Fahrzeug anlegen",
    })
