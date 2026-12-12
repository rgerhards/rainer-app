from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe
from PIL import Image

from .dish_forms import DishForm
from .images import dish_photo_variant
from .models import Dish


def _dishes_for(user):
    return Dish.objects.filter(owner=user).defer("photo").annotate(has_photo=Q(photo__isnull=False))


@login_required
@require_safe
@never_cache
def dish_list(request):
    dishes = Dish.objects.filter(owner=request.user).only("name").order_by("name", "pk")
    page = Paginator(dishes, 40).get_page(request.GET.get("seite"))
    return render(request, "lunch/dish_list.html", {"page": page})


@login_required
@require_safe
@never_cache
def dish_detail(request, pk):
    dish = get_object_or_404(_dishes_for(request.user), pk=pk)
    return render(request, "lunch/dish_detail.html", {"dish": dish})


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
