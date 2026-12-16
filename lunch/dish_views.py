import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, F, Max, Prefetch, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import slugify
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe
from PIL import Image

from .dish_forms import DishForm
from .images import dish_photo_variant
from .models import Dish, DishTag, LunchEntry
from .recipes import scaled_ingredients, schema_org, wanted_servings


DISH_VIEWS = {
    "alle": "Alle",
    "favoriten": "Favoriten",
    "lange-nicht": "Lange nicht gegessen",
    "neu": "Zuletzt angelegt",
}
MAX_QUERY = 100


def _is_id(value):
    return value.isascii() and value.isdigit() and len(value) < 19


def visible_dishes(user):
    """All dishes the user may see. Family sharing would widen this one place."""
    return Dish.objects.filter(owner=user)


def _dishes_for(user):
    return visible_dishes(user).defer("photo").annotate(has_photo=Q(photo__isnull=False))


def _with_history(dishes, user):
    eaten = Q(lunchentry__owner=user)
    return dishes.annotate(
        eaten_count=Count("lunchentry", filter=eaten),
        last_eaten=Max("lunchentry__date", filter=eaten),
    )


@login_required
@require_safe
@never_cache
def dish_list(request):
    view = request.GET.get("ansicht", "alle")
    if view not in DISH_VIEWS:
        view = "alle"
    query = " ".join(request.GET.get("q", "").split())[:MAX_QUERY]
    tags = DishTag.objects.filter(owner=request.user).annotate(uses=Count("dishes")).filter(uses__gt=0).order_by("name_key", "pk")
    active_tag = tags.filter(pk=request.GET.get("schlagwort")).first() if _is_id(request.GET.get("schlagwort", "")) else None

    matching = visible_dishes(request.user)
    for word in query.split():
        matching = matching.filter(
            Q(name__icontains=word) | Q(ingredients__icontains=word) | Q(tags__name__icontains=word),
        )
    if active_tag:
        matching = matching.filter(tags=active_tag)
    if view == "favoriten":
        matching = matching.filter(favorite=True)

    dishes = _with_history(
        Dish.objects.filter(pk__in=matching.values("pk")).defer("photo", "recipe", "steps", "ingredients"),
        request.user,
    ).annotate(has_photo=Q(photo__isnull=False)).prefetch_related(
        Prefetch("tags", queryset=DishTag.objects.order_by("name_key")),
    )
    if view == "lange-nicht":
        dishes = dishes.order_by(F("last_eaten").asc(nulls_first=True), "name", "pk")
    elif view == "neu":
        dishes = dishes.order_by("-pk")
    else:
        dishes = dishes.order_by("name", "pk")

    params = request.GET.copy()
    params.pop("seite", None)
    return render(request, "lunch/dish_list.html", {
        "page": Paginator(dishes, 40).get_page(request.GET.get("seite")),
        "views": DISH_VIEWS,
        "active_view": view,
        "query": query,
        "tags": tags,
        "active_tag": active_tag,
        "filtered": bool(query or active_tag or view == "favoriten"),
        "page_query": params.urlencode(),
    })


@login_required
@require_safe
@never_cache
def dish_detail(request, pk):
    dish = get_object_or_404(_with_history(_dishes_for(request.user), request.user).prefetch_related("tags"), pk=pk)
    servings = wanted_servings(dish, request.GET.get("portionen"))
    entries = LunchEntry.objects.filter(owner=request.user, dish=dish).only("date")
    return render(request, "lunch/dish_detail.html", {
        "dish": dish,
        "servings": servings,
        "ingredients": scaled_ingredients(dish.ingredient_lines, dish.servings, servings),
        "recent_entries": entries[:8],
        "photo_entries": entries.filter(photo__isnull=False),
    })


@login_required
@require_safe
@never_cache
def dish_cook(request, pk):
    dish = get_object_or_404(_dishes_for(request.user), pk=pk)
    servings = wanted_servings(dish, request.GET.get("portionen"))
    return render(request, "lunch/dish_cook.html", {
        "dish": dish,
        "servings": servings,
        "ingredients": scaled_ingredients(dish.ingredient_lines, dish.servings, servings),
    })


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def dish_create(request):
    return _dish_form(request, Dish(owner=request.user))


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def dish_edit(request, pk):
    dish = get_object_or_404(_dishes_for(request.user), pk=pk)
    return _dish_form(request, dish)


def _dish_form(request, dish):
    submitted = request.method == "POST"
    form = DishForm(request.POST if submitted else None, request.FILES if submitted else None, instance=dish)
    if submitted and form.save_if_valid():
        messages.success(request, "Gericht gespeichert.")
        return redirect("lunch:dish_detail", pk=dish.pk)
    return render(request, "lunch/dish_form.html", {"form": form, "dish": dish})


@login_required
@require_POST
def dish_favorite(request, pk):
    dish = get_object_or_404(visible_dishes(request.user).only("pk", "favorite"), pk=pk)
    dish.favorite = request.POST.get("favorit") == "1"
    dish.save(update_fields=["favorite"])
    return redirect("lunch:dish_detail", pk=dish.pk)


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def dish_delete(request, pk):
    dish = get_object_or_404(
        _with_history(visible_dishes(request.user).only("pk", "name", "owner"), request.user), pk=pk,
    )
    if request.method == "POST":
        owner_id = dish.owner_id
        dish.delete()
        DishTag.objects.filter(owner_id=owner_id, dishes__isnull=True).delete()
        messages.success(request, "Gericht gelöscht. Die Mittagessen-Einträge bleiben erhalten.")
        return redirect("lunch:dishes")
    return render(request, "lunch/dish_delete.html", {"dish": dish})


@login_required
@require_safe
@never_cache
def dish_export(request, pk):
    dish = get_object_or_404(visible_dishes(request.user).defer("photo"), pk=pk)
    filename = (slugify(dish.name.splitlines()[0])[:60] or "rezept") + ".json"
    return _json_download(schema_org(dish), filename)


@login_required
@require_safe
@never_cache
def dish_export_all(request):
    dishes = visible_dishes(request.user).defer("photo").prefetch_related("tags").order_by("name", "pk")
    return _json_download([schema_org(dish) for dish in dishes], "rezepte.json")


def _json_download(data, filename):
    response = HttpResponse(
        json.dumps(data, ensure_ascii=False, indent=2), content_type="application/ld+json; charset=utf-8",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required
@require_safe
@never_cache
def dish_photo(request, pk, *, thumbnail=False):
    dish = get_object_or_404(
        Dish.objects.only("photo"), owner=request.user, pk=pk, photo__isnull=False,
    )
    try:
        photo = dish_photo_variant(bytes(dish.photo), thumbnail=thumbnail)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
        raise Http404 from error
    return HttpResponse(photo, content_type="image/jpeg")
