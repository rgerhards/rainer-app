from datetime import timedelta
from urllib.parse import urljoin
from uuid import uuid4

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from . import recipe_fetch
from .dish_forms import DishForm
from .dish_views import visible_dishes
from .images import normalize_dish_photo
from .models import Dish, RecipeImport
from .recipe_import import ImportError_, read_file, read_html, read_text

MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_TEXT = 100_000
TEXT_CHARSETS = {"utf-8", "utf8", "iso-8859-1", "latin-1", "iso-8859-15", "windows-1252", "cp1252", "us-ascii", "ascii"}
FORMATS = ".json,.jsonld,.html,.htm,.zip,.paprikarecipes,.paprikarecipe,.mmf,.mm,.cook,.txt,.gz"


class ImportFileForm(forms.Form):
    datei = forms.FileField(
        label="Rezeptdatei",
        widget=forms.FileInput(attrs={"accept": FORMATS}),
        help_text="schema.org-JSON oder -HTML, Paprika, Mealie- und Tandoor-Export (auch ZIP), "
                  "Meal-Master, Cooklang oder Textdatei. Höchstens 50 MB.",
    )

    def clean_datei(self):
        upload = self.cleaned_data["datei"]
        if upload.size > MAX_FILE_BYTES:
            raise forms.ValidationError("Die Datei darf höchstens 50 MB groß sein.")
        return upload


class ImportTextForm(forms.Form):
    text = forms.CharField(
        label="Rezepttext",
        max_length=MAX_TEXT,
        widget=forms.Textarea(attrs={"rows": 10}),
        help_text="Name in die erste Zeile. Abschnitte wie „Zutaten“ und „Zubereitung“ werden erkannt.",
    )


class ImportUrlForm(forms.Form):
    adresse = forms.CharField(
        label="Internetadresse",
        max_length=2000,
        widget=forms.URLInput(attrs={"placeholder": "https://", "autocomplete": "off", "inputmode": "url"}),
        help_text="Funktioniert mit Seiten, die das Rezept im schema.org-Format auszeichnen, "
                  "wie die meisten Rezeptportale und Blogs.",
    )


def _drafts_for(user):
    return RecipeImport.objects.filter(owner=user)


def _forms(request, **bound):
    return {
        "file_form": bound.get("file_form") or ImportFileForm(),
        "text_form": bound.get("text_form") or ImportTextForm(),
        "url_form": bound.get("url_form") or ImportUrlForm(),
    }


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def dish_import(request):
    _drafts_for(request.user).filter(created_at__lt=timezone.now() - timedelta(days=1)).delete()
    if request.method != "POST":
        pending = _drafts_for(request.user).order_by("-created_at").values_list("batch", flat=True).first()
        return render(request, "lunch/dish_import.html", {**_forms(request), "pending": pending})

    kind = request.POST.get("art")
    bound = {}
    drafts, error, source_url = None, None, ""
    if kind == "datei":
        form = bound["file_form"] = ImportFileForm(request.POST, request.FILES)
        if form.is_valid():
            upload = form.cleaned_data["datei"]
            try:
                drafts = read_file(upload.name, upload.read(MAX_FILE_BYTES + 1))
            except ImportError_ as failure:
                error = str(failure)
    elif kind == "text":
        form = bound["text_form"] = ImportTextForm(request.POST)
        if form.is_valid():
            try:
                drafts = read_text(form.cleaned_data["text"])
            except ImportError_ as failure:
                error = str(failure)
    elif kind == "adresse":
        form = bound["url_form"] = ImportUrlForm(request.POST)
        if form.is_valid():
            try:
                source_url, drafts = _from_url(form.cleaned_data["adresse"])
            except (recipe_fetch.FetchError, ImportError_) as failure:
                error = str(failure)
    else:
        form = None

    if drafts is not None and not error:
        if not drafts:
            error = ("Darin wurde kein Rezept gefunden. Bei einer Internetadresse hilft oft, den Text der Seite "
                     "zu kopieren und über „Text einfügen“ zu übernehmen.")
    if error and form is not None:
        form.add_error(None, error)
    if not drafts or error:
        return render(request, "lunch/dish_import.html", {**_forms(request, **bound), "active": kind}, status=400)

    if source_url:
        for draft in drafts:
            draft.source = draft.source or source_url
        if len(drafts) == 1 and isinstance(drafts[0].image_url, str) and drafts[0].image_url and drafts[0].photo is None:
            drafts[0].photo = _download_image(urljoin(source_url, drafts[0].image_url))
    batch = _store(request.user, drafts)
    first = _drafts_for(request.user).filter(batch=batch).first()
    if len(drafts) == 1:
        return redirect("lunch:dish_import_edit", pk=first.pk)
    return redirect("lunch:dish_import_review", batch=batch)


def _from_url(url):
    final_url, content_type, body = recipe_fetch.fetch(url)
    text = body.decode(_charset(content_type), errors="replace")
    if "json" in content_type:
        return final_url, read_text(text)
    return final_url, read_html(text)


def _charset(content_type):
    for part in content_type.split(";")[1:]:
        key, _, value = part.strip().partition("=")
        if key.lower() == "charset" and value.strip().strip('"'):
            candidate = value.strip().strip('"').lower()
            return candidate if candidate in TEXT_CHARSETS else "utf-8"
    return "utf-8"


def _download_image(url):
    try:
        _, content_type, body = recipe_fetch.fetch(
            url, max_bytes=recipe_fetch.MAX_IMAGE_BYTES, accept="image/jpeg,image/png,image/webp",
        )
    except recipe_fetch.FetchError:
        return None
    return body if content_type.startswith("image/") else None


def _normalized_photo(photo):
    if not photo:
        return None
    try:
        return normalize_dish_photo(ContentFile(photo, name="import"))
    except forms.ValidationError:
        return None


def _store(user, drafts):
    batch = uuid4()
    with transaction.atomic():
        _drafts_for(user).delete()
        RecipeImport.objects.bulk_create([
            RecipeImport(owner=user, batch=batch, position=index, data=draft.as_data(),
                         photo=_normalized_photo(draft.photo))
            for index, draft in enumerate(drafts)
        ])
    return batch


def form_data(data, name=None):
    return {
        "name": name or data.get("name", ""),
        "servings": data.get("servings") or "",
        "total_minutes": data.get("total_minutes") or "",
        "source": data.get("source", ""),
        "ingredients": "\n".join(data.get("ingredients", []))[:10000],
        "steps": "\n".join(data.get("steps", []))[:20000],
        "recipe": data.get("notes", ""),
        "tag_names": ", ".join(data.get("tags", [])),
    }


def _duplicates(user, drafts):
    """Map draft pk to the existing dish with the same name or source address."""
    dishes = visible_dishes(user).only("pk", "name", "name_key", "source")
    by_name = {dish.name_key: dish for dish in dishes}
    by_source = {dish.source.strip(): dish for dish in dishes if dish.source.strip()}
    result = {}
    for draft in drafts:
        source = (draft.data.get("source") or "").strip()
        match = by_name.get(Dish.key_for_name(draft.data.get("name", ""))) or (by_source.get(source) if source else None)
        if match:
            result[draft.pk] = match
    return result


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def dish_import_review(request, batch):
    drafts = list(_drafts_for(request.user).filter(batch=batch).defer("photo").annotate(has_photo=Q(photo__isnull=False)))
    if not drafts:
        messages.info(request, "Dieser Import ist abgeschlossen oder abgelaufen.")
        return redirect("lunch:dishes")
    duplicates = _duplicates(request.user, drafts)

    if request.method == "POST":
        if request.POST.get("aktion") == "verwerfen":
            _drafts_for(request.user).filter(batch=batch).delete()
            messages.success(request, "Import verworfen.")
            return redirect("lunch:dishes")
        selected = {value for value in request.POST.getlist("auswahl") if value.isascii() and value.isdigit()}
        created, failed = _create_dishes(
            request.user, [draft for draft in drafts if str(draft.pk) in selected], duplicates,
        )
        _drafts_for(request.user).filter(batch=batch).delete()
        if created:
            messages.success(request, f"{created} Rezept{'e' if created != 1 else ''} übernommen.")
        if failed:
            messages.warning(request, f"{failed} Rezept{'e' if failed != 1 else ''} konnte{'n' if failed != 1 else ''} nicht übernommen werden.")
        if not created and not failed:
            messages.info(request, "Keine Rezepte ausgewählt, der Import wurde verworfen.")
        return redirect("lunch:dishes")

    rows = [{"draft": draft, "duplicate": duplicates.get(draft.pk)} for draft in drafts]
    return render(request, "lunch/dish_import_review.html", {"rows": rows, "batch": batch})


def _free_name(user, name):
    candidate = f"{name} (Import)"
    number = 2
    while visible_dishes(user).filter(name_key=Dish.key_for_name(candidate)).exists():
        candidate = f"{name} (Import {number})"
        number += 1
    return candidate


def _create_dishes(user, drafts, duplicates):
    created = failed = 0
    for draft in drafts:
        name = draft.data.get("name", "")
        if draft.pk in duplicates or visible_dishes(user).filter(name_key=Dish.key_for_name(name)).exists():
            name = _free_name(user, name)
        dish = Dish(owner=user)
        form = DishForm(form_data(draft.data, name), instance=dish)
        if form.save_if_valid():
            created += 1
            photo = RecipeImport.objects.filter(pk=draft.pk).values_list("photo", flat=True).first()
            if photo:
                Dish.objects.filter(pk=dish.pk).update(photo=photo)
        else:
            failed += 1
    return created, failed


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def dish_import_edit(request, pk):
    draft = get_object_or_404(_drafts_for(request.user).defer("photo").annotate(has_photo=Q(photo__isnull=False)), pk=pk)
    dish = Dish(owner=request.user)
    submitted = request.method == "POST"
    if submitted:
        form = DishForm(request.POST, request.FILES, instance=dish)
    else:
        form = DishForm(initial=form_data(draft.data), instance=dish)
    if submitted and form.save_if_valid():
        if draft.has_photo and not form.cleaned_data.get("upload") and request.POST.get("ohne_importfoto") != "1":
            photo = RecipeImport.objects.filter(pk=draft.pk).values_list("photo", flat=True).first()
            Dish.objects.filter(pk=dish.pk).update(photo=photo)
        draft.delete()
        messages.success(request, "Rezept übernommen.")
        if _drafts_for(request.user).filter(batch=draft.batch).exists():
            return redirect("lunch:dish_import_review", batch=draft.batch)
        return redirect("lunch:dish_detail", pk=dish.pk)
    duplicate = _duplicates(request.user, [draft]).get(draft.pk)
    remaining = _drafts_for(request.user).filter(batch=draft.batch).count()
    return render(request, "lunch/dish_form.html", {
        "form": form, "dish": dish, "import_draft": draft, "duplicate": duplicate, "remaining": remaining,
    })


@login_required
@require_POST
def dish_import_discard(request, pk):
    draft = get_object_or_404(_drafts_for(request.user).only("pk", "batch"), pk=pk)
    batch = draft.batch
    draft.delete()
    if _drafts_for(request.user).filter(batch=batch).exists():
        return redirect("lunch:dish_import_review", batch=batch)
    messages.info(request, "Import verworfen.")
    return redirect("lunch:dishes")


@login_required
@require_safe
@never_cache
def dish_import_photo(request, pk):
    draft = get_object_or_404(_drafts_for(request.user).only("photo"), pk=pk, photo__isnull=False)
    return HttpResponse(bytes(draft.photo), content_type="image/jpeg")

