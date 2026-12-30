from io import BytesIO

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import FileResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from core.images import MAX_UPLOAD_BYTES

from .plan_access import editable_drafts
from .portfolio_models import PlanningTask


class TravelDocumentForm(forms.Form):
    file = forms.FileField(label="Datei", help_text="Bis zu 12 MB pro Datei.", max_length=255)

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if upload.size > MAX_UPLOAD_BYTES:
            raise forms.ValidationError("Wähle eine Datei mit höchstens 12 MB.")
        return upload


class PlanningTaskForm(forms.ModelForm):
    expected_version = forms.IntegerField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = PlanningTask
        fields = ["title", "due"]
        widgets = {"due": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.initial["expected_version"] = self.instance.version

    def clean(self):
        cleaned_data = super().clean()
        if self.instance.pk and cleaned_data.get("expected_version") != self.instance.version:
            raise forms.ValidationError("Die Aufgabe wurde inzwischen geändert. Öffne sie erneut.")
        return cleaned_data


def _editable_draft(request, pk):
    drafts = editable_drafts(request.user).select_related("space")
    if request.method == "POST":
        drafts = drafts.select_for_update(of=("self",))
    return get_object_or_404(drafts, pk=pk)


def _form_page(request, draft, title, *, form=None, item=None):
    return render(request, "vacations/portfolio_form.html", {
        "draft": draft, "title": title, "form": form, "item": item,
    })


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@transaction.atomic
def document_upload(request, pk):
    draft = _editable_draft(request, pk)
    post = request.method == "POST"
    form = TravelDocumentForm(request.POST if post else None, request.FILES if post else None)
    if post and form.is_valid():
        file = form.cleaned_data["file"]
        draft.documents.create(filename=file.name, content=file.read())
        messages.success(request, "Dokument hochgeladen.")
        return redirect("vacations:itinerary", draft.pk)
    return _form_page(request, draft, "Dokument hochladen", form=form)


@login_required
@never_cache
@require_safe
def document_download(request, pk, document_pk):
    draft = _editable_draft(request, pk)
    document = get_object_or_404(draft.documents, pk=document_pk)
    response = FileResponse(
        BytesIO(bytes(document.content)),
        as_attachment=True,
        filename=document.filename,
        content_type="application/octet-stream",
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@transaction.atomic
def document_delete(request, pk, document_pk):
    draft = _editable_draft(request, pk)
    document = get_object_or_404(draft.documents.listed(), pk=document_pk)
    if request.method == "POST":
        document.delete()
        messages.success(request, "Dokument gelöscht.")
        return redirect("vacations:itinerary", draft.pk)
    return _form_page(request, draft, "Dokument löschen", item=document.filename)


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@transaction.atomic
def task_edit(request, pk, task_pk=None):
    draft = _editable_draft(request, pk)
    task = (
        get_object_or_404(draft.planning_tasks, pk=task_pk)
        if task_pk is not None
        else PlanningTask(draft=draft)
    )
    post = request.method == "POST"
    form = PlanningTaskForm(request.POST if post else None, instance=task)
    if post and form.is_valid():
        if task.pk:
            task.version += 1
        form.save()
        messages.success(request, "Aufgabe gespeichert.")
        return redirect("vacations:itinerary", draft.pk)
    title = "Aufgabe bearbeiten" if task_pk is not None else "Aufgabe hinzufügen"
    return _form_page(request, draft, title, form=form)


@login_required
@never_cache
@require_POST
@transaction.atomic
def task_done(request, pk, task_pk):
    draft = _editable_draft(request, pk)
    task = get_object_or_404(draft.planning_tasks, pk=task_pk)
    state = request.POST.get("done")
    if state not in {"yes", "no"}:
        return HttpResponseBadRequest("Wähle einen gültigen Aufgabenstatus.")
    task.done = state == "yes"
    task.save(update_fields=["done"])
    return redirect("vacations:itinerary", draft.pk)


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@transaction.atomic
def task_delete(request, pk, task_pk):
    draft = _editable_draft(request, pk)
    task = get_object_or_404(draft.planning_tasks, pk=task_pk)
    if request.method == "POST":
        task.delete()
        messages.success(request, "Aufgabe gelöscht.")
        return redirect("vacations:itinerary", draft.pk)
    return _form_page(request, draft, "Aufgabe löschen", item=task.title)
