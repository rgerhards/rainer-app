from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from core.images import normalize_photo

from .models import Hike, HikePhoto


def _gallery_url(pk):
    return f"{reverse('tracks:hike', args=[pk])}#wanderfotos"


@login_required
@require_POST
def upload(request, pk):
    hike = get_object_or_404(Hike.objects.only("pk"), pk=pk, owner=request.user)
    uploaded = request.FILES.get("photo")
    if uploaded is None:
        messages.error(request, "Wähle ein Foto zum Hochladen aus.")
        return redirect("tracks:hike", pk=pk)

    try:
        _, jpeg = normalize_photo(uploaded, max_edge=2048, qualities=(85,))
    except forms.ValidationError as error:
        for message in error.messages:
            messages.error(request, message)
        return redirect("tracks:hike", pk=pk)

    hike.photos.create(image=jpeg)
    messages.success(request, "Foto hinzugefügt.")
    return redirect(_gallery_url(pk))


@login_required
@require_safe
@never_cache
def image(request, pk, photo_pk):
    photo = get_object_or_404(HikePhoto.objects.only("image"), pk=photo_pk, hike_id=pk, hike__owner=request.user)
    return HttpResponse(bytes(photo.image), content_type="image/jpeg")


@login_required
@require_POST
def delete(request, pk, photo_pk):
    photo = get_object_or_404(HikePhoto.objects.only("pk"), pk=photo_pk, hike_id=pk, hike__owner=request.user)
    photo.delete()
    messages.success(request, "Foto entfernt.")
    return redirect(_gallery_url(pk))
