from hashlib import sha256

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, F
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from .bases import accommodation_bases
from .forms import VacationCommentForm, VacationPhotoForm, VacationStopForm
from .models import Vacation, VacationPhoto
from .places import linked_tracks, timeline_places, track_places


def _detail_section(vacation, section):
    return redirect(f"{reverse('vacations:detail', args=[vacation.pk])}#{section}")


@transaction.atomic
def _save_photo(vacation, form):
    # Lock the parent so concurrent uploads cannot choose the same slot.
    Vacation.objects.select_for_update().only("id").get(pk=vacation.pk)
    current = dict(vacation.photos.values_list("slot", "checksum"))
    original, image = form.cleaned_data["photo"]
    checksum = sha256(original).hexdigest()
    if checksum in current.values():
        return True
    slot = next((slot for slot in range(1, VacationPhoto.MAX_PHOTOS + 1) if slot not in current), None)
    if slot is None:
        form.add_error("photo", "Für diese Reise sind bereits drei Bilder gespeichert.")
        return False
    vacation.photos.create(slot=slot, checksum=checksum, original_image=original, image=image)
    return True


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
def detail(request, pk):
    vacation = get_object_or_404(Vacation.objects.filter(source__owner=request.user), pk=pk)
    comment = None
    comment_form = VacationCommentForm(vacation)
    if request.method != "POST" and (comment_id := request.GET.get("kommentar")):
        if not comment_id.isascii() or not comment_id.isdecimal() or len(comment_id) > 18:
            return HttpResponseBadRequest()
        comment = get_object_or_404(vacation.comments, pk=comment_id)
        comment_form = VacationCommentForm(vacation, initial={"day": comment.day, "text": comment.text})
    photo_form = VacationPhotoForm()
    edit_stop = None
    if stop_id := request.GET.get("ort"):
        if not stop_id.isascii() or not stop_id.isdecimal() or len(stop_id) > 18:
            return HttpResponseBadRequest()
        edit_stop = get_object_or_404(vacation.stops, pk=stop_id)
    stop_form = VacationStopForm(instance=edit_stop)
    if request.method == "POST":
        action = request.POST.get("action")
        if action in {"save-comment", "remove-comment"}:
            comment_id = request.POST.get("comment_id", "")
            if comment_id or action == "remove-comment":
                if not comment_id.isascii() or not comment_id.isdecimal() or len(comment_id) > 18:
                    return HttpResponseBadRequest()
                comment = get_object_or_404(vacation.comments, pk=comment_id)
            if action == "remove-comment":
                comment.delete()
                messages.success(request, "Kommentar gelöscht.")
                return _detail_section(vacation, "reisetagebuch")
            comment_form = VacationCommentForm(vacation, request.POST)
            if comment_form.is_valid():
                if comment is None:
                    vacation.comments.create(**comment_form.cleaned_data)
                else:
                    comment.day = comment_form.cleaned_data["day"]
                    comment.text = comment_form.cleaned_data["text"]
                    comment.save(update_fields=["day", "text"])
                messages.success(request, "Kommentar gespeichert.")
                return _detail_section(vacation, "reisetagebuch")
        elif action == "upload-photo":
            photo_form = VacationPhotoForm(request.POST, request.FILES)
            if photo_form.is_valid() and _save_photo(vacation, photo_form):
                messages.success(request, "Bild gespeichert.")
                return _detail_section(vacation, "reisebilder")
        elif action in {"remove-photo", "select-cover"}:
            photo_id = request.POST.get("photo_id", "")
            if not photo_id.isascii() or not photo_id.isdecimal() or len(photo_id) > 18:
                return HttpResponseBadRequest()
            with transaction.atomic():
                # Serialize photo changes with uploads and other cover selections.
                get_object_or_404(Vacation.objects.select_for_update().only("id"), pk=vacation.pk)
                item = get_object_or_404(vacation.photos.only("is_cover"), pk=photo_id)
                if action == "remove-photo":
                    item.delete()
                    messages.success(request, "Bild entfernt.")
                else:
                    if not item.is_cover:
                        vacation.photos.filter(is_cover=True).update(is_cover=False)
                        item.is_cover = True
                        item.save(update_fields=["is_cover"])
                    messages.success(request, "Übersichtsfoto gespeichert.")
            return _detail_section(vacation, "reisebilder")
        elif action == "add-stop":
            stop_form = VacationStopForm(request.POST, instance=edit_stop)
            if stop_form.is_valid():
                stop = stop_form.save(commit=False)
                stop.vacation = vacation
                stop.save()
                messages.success(request, "Ort geändert." if edit_stop else "Ort hinzugefügt.")
                return _detail_section(vacation, "reiseorte")
        elif action == "remove-stop":
            stop_id = request.POST.get("stop_id", "")
            if not stop_id.isascii() or not stop_id.isdecimal() or len(stop_id) > 18:
                return HttpResponseBadRequest()
            get_object_or_404(vacation.stops, pk=stop_id).delete()
            messages.success(request, "Ort entfernt.")
            return _detail_section(vacation, "reiseorte")
        else:
            return HttpResponseBadRequest()

    photos = list(vacation.photos.only("slot", "is_cover"))
    cover_photo_id = next((item.pk for item in photos if item.is_cover), photos[0].pk if photos else None)
    stops = list(vacation.stops.all())
    inferred = track_places(vacation, request.user)
    timeline, timeline_limited, timeline_boundary_paths, journey_hidden = timeline_places(vacation, request.user)
    markers = [
        {"label": stop.name, "point": [float(stop.latitude), float(stop.longitude)], "inferred": False}
        for stop in stops
    ] + [{"label": place["label"], "point": place["point"], "inferred": True} for place in inferred]
    stays = list(
        vacation.stays.filter(accommodation__owner=request.user)
        .select_related("accommodation").annotate(invoice_count=Count("invoices"))
    )
    base = accommodation_bases(stays).get(vacation.pk)
    if base:
        markers.append({
            "label": f"Basislager: {base.name}",
            "point": [float(base.latitude), float(base.longitude)],
            "base": True,
            "inferred": False,
        })
    return render(request, "vacations/detail.html", {
        "vacation": vacation,
        "stays": stays,
        "base": base,
        "comment_form": comment_form,
        "edit_comment": comment,
        "comments": vacation.comments.order_by(F("day").asc(nulls_first=True), "pk"),
        "photo_form": photo_form,
        "photos": photos,
        "cover_photo_id": cover_photo_id,
        "can_upload_photo": len(photos) < VacationPhoto.MAX_PHOTOS,
        "stop_form": stop_form,
        "edit_stop": edit_stop,
        "stops": stops,
        "inferred": inferred,
        "markers": markers,
        "track_assignments": linked_tracks(vacation, request.user),
        "timeline": timeline,
        "timeline_limited": timeline_limited,
        "timeline_boundary_paths": timeline_boundary_paths,
        "journey_hidden": journey_hidden,
        "home_name": settings.VACATION_HOME["name"],
    })


@login_required
@require_safe
@never_cache
def photo(request, pk, photo_pk):
    item = get_object_or_404(
        VacationPhoto.objects.only("image"),
        vacation_id=pk, pk=photo_pk, vacation__source__owner=request.user,
    )
    return HttpResponse(bytes(item.image), content_type="image/jpeg")
