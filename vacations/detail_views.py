from hashlib import sha256

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, F
from django.http import Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe
from core.modules import module_active

from .bases import accommodation_bases
from .atlas_forms import QuickLinkForm
from .forms import VacationCommentForm, VacationPhotoForm, VacationStopForm
from .models import Accommodation, Vacation, VacationComment, VacationPhoto
from .sharing import owned_comments, visible_comments
from .trip_days import trip_days
from .places import journey_flights, linked_tracks, timeline_places, track_places


@login_required
@require_safe
@never_cache
def journey(request, pk):
    if not module_active(request.user, "timeline"):
        raise Http404
    vacation = get_object_or_404(Vacation.objects.filter(source__owner=request.user), pk=pk)
    timeline, limited, boundary, _, _ = timeline_places(vacation, request.user, journey=True)
    flights, truncated = journey_flights(vacation, request.user)
    return JsonResponse({
        "timeline": timeline, "flights": flights,
        "limited": limited or truncated, "boundary_paths": boundary,
    })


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


class HotelLocationForm(forms.Form):
    accommodation_id = forms.CharField(label="Unterkunft", required=False)
    latitude = forms.DecimalField(label="Breitengrad", min_value=-90, max_value=90, decimal_places=6)
    longitude = forms.DecimalField(label="Längengrad", min_value=-180, max_value=180, decimal_places=6)
    name = forms.CharField(label="Name der Unterkunft", max_length=180, required=False)
    location = forms.CharField(label="Ort", max_length=200, required=False)


@transaction.atomic
def _save_hotel(vacation, owner, data):
    # Serialize creation from the map for the same trip.
    Vacation.objects.select_for_update().only("id").get(pk=vacation.pk)
    accommodations = Accommodation.objects.filter(owner=owner)
    linked = accommodations.filter(stays__vacation=vacation)
    accommodation_id = data["accommodation_id"]
    coordinates = {field: data[field] for field in ("latitude", "longitude")}
    if accommodation_id:
        if not accommodation_id.isascii() or not accommodation_id.isdecimal() or len(accommodation_id) > 18:
            return "Wähle eine Unterkunft dieser Reise aus."
        accommodation = linked.select_for_update(of=("self",)).filter(pk=accommodation_id).first()
        if accommodation is None:
            return "Wähle eine Unterkunft dieser Reise aus."
        accommodation.latitude = coordinates["latitude"]
        accommodation.longitude = coordinates["longitude"]
        accommodation.save(update_fields=["latitude", "longitude"])
        return ""
    if linked.exists():
        return "Wähle eine Unterkunft dieser Reise aus."
    name, location = data["name"], data["location"]
    if not name or not location:
        return "Gib Name und Ort der neuen Unterkunft an."
    duplicate_error = "Diese Unterkunft ist bereits gespeichert. Ordne sie der Reise über die Unterkunftsliste zu."
    if accommodations.filter(name__iexact=name, location__iexact=location).exists():
        return duplicate_error
    accommodation, created = accommodations.get_or_create(
        owner=owner, name=name, location=location, defaults=coordinates,
    )
    if not created:
        return duplicate_error
    vacation.stays.create(accommodation=accommodation)
    return ""


@login_required
@require_http_methods(["GET", "HEAD", "POST"])
@never_cache
@transaction.atomic
def detail(request, pk):
    trips = Vacation.objects.filter(source__owner=request.user)
    if request.method == "POST":
        trips = trips.select_for_update(of=("self",))
    vacation = get_object_or_404(trips, pk=pk)
    own_comments = owned_comments(request.user).filter(vacation=vacation)
    private_stops = vacation.stops.filter(shared=False)
    if request.method == "GET" and request.session.get("home_trip") != pk:
        request.session["home_trip"] = pk
    comment = None
    comment_form = VacationCommentForm(vacation)
    if request.method != "POST" and (comment_id := request.GET.get("kommentar")):
        if not comment_id.isascii() or not comment_id.isdecimal() or len(comment_id) > 18:
            return HttpResponseBadRequest()
        comment = get_object_or_404(own_comments, pk=comment_id)
        if comment.shares.exists():
            return redirect("vacations:private_entry", comment.pk)
        comment_form = VacationCommentForm(
            vacation, initial={"day": comment.day, "text": comment.text},
            max_length=50_000 if comment.kind == VacationComment.Kind.NOTE else 5000,
        )
    photo_form = VacationPhotoForm()
    hotel_error = ""
    hotel_data = {}
    edit_stop = None
    if stop_id := request.GET.get("ort"):
        if not stop_id.isascii() or not stop_id.isdecimal() or len(stop_id) > 18:
            return HttpResponseBadRequest()
        edit_stop = get_object_or_404(private_stops, pk=stop_id)
    stop_form = VacationStopForm(instance=edit_stop)
    if request.method == "POST":
        action = request.POST.get("action")
        if action in {"save-comment", "remove-comment"}:
            comment_id = request.POST.get("comment_id", "")
            if comment_id or action == "remove-comment":
                if not comment_id.isascii() or not comment_id.isdecimal() or len(comment_id) > 18:
                    return HttpResponseBadRequest()
                comment = get_object_or_404(own_comments.select_for_update(of=("self",)), pk=comment_id)
            if action == "remove-comment":
                comment.delete()
                messages.success(request, "Kommentar gelöscht.")
                return _detail_section(vacation, "reisetagebuch")
            comment_form = VacationCommentForm(
                vacation, request.POST,
                max_length=50_000 if comment and comment.kind == VacationComment.Kind.NOTE else 5000,
            )
            if comment_form.is_valid():
                if comment is None:
                    vacation.comments.create(author=request.user, **comment_form.cleaned_data)
                elif comment.shares.exists():
                    comment_form.add_error(None, "Dieser Eintrag ist geteilt. Öffne ihn über „Bearbeiten“, um die Empfänger zu bestätigen.")
                elif request.POST.get("version", str(comment.version)) != str(comment.version):
                    comment_form.add_error(None, "Der Eintrag wurde inzwischen geändert. Vergleiche beide Fassungen vor dem Speichern.")
                else:
                    comment.day = comment_form.cleaned_data["day"]
                    comment.text = comment_form.cleaned_data["text"]
                    comment.version += 1
                    comment.save(update_fields=["author", "day", "text", "version"])
                if not comment_form.errors:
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
            get_object_or_404(private_stops, pk=stop_id).delete()
            messages.success(request, "Ort entfernt.")
            return _detail_section(vacation, "reiseorte")
        elif action == "save-hotel":
            hotel_data = {field: request.POST.get(field, "") for field in HotelLocationForm.base_fields}
            hotel_form = HotelLocationForm(hotel_data)
            if hotel_form.is_valid():
                hotel_error = _save_hotel(vacation, request.user, hotel_form.cleaned_data)
                if not hotel_error:
                    messages.success(request, "Lage der Unterkunft gespeichert.")
                    return _detail_section(vacation, "reiseorte")
            else:
                field, errors = next(iter(hotel_form.errors.items()))
                hotel_error = f"{hotel_form[field].label}: {errors[0]}"
        else:
            return HttpResponseBadRequest()

    photos = list(vacation.photos.only("slot", "is_cover"))
    cover_photo_id = next((item.pk for item in photos if item.is_cover), photos[0].pk if photos else None)
    stops = list(vacation.stops.all())
    tracks_enabled = module_active(request.user, "tracks")
    timeline_enabled = module_active(request.user, "timeline")
    inferred = track_places(vacation, request.user) if tracks_enabled else []
    timeline, timeline_limited, timeline_boundary_paths, journey_hidden, extra_paths = (
        timeline_places(vacation, request.user) if timeline_enabled else ([], False, False, False, False)
    )
    markers = [
        {"label": stop.name, "point": [float(stop.latitude), float(stop.longitude)], "inferred": False}
        for stop in stops
    ] + [{"label": place["label"], "point": place["point"], "inferred": True} for place in inferred]
    stays = list(
        vacation.stays.filter(accommodation__owner=request.user)
        .select_related("accommodation").annotate(invoice_count=Count("invoices"))
    )
    hotel_options = sorted(
        {stay.accommodation_id: stay.accommodation for stay in stays}.values(),
        key=lambda item: (item.name.casefold(), item.location.casefold(), item.pk),
    )
    base = accommodation_bases(stays).get(vacation.pk)
    if base:
        markers.append({
            "label": f"Basislager: {base.name}",
            "point": [float(base.latitude), float(base.longitude)],
            "base": True,
            "inferred": False,
        })
    else:
        markers.extend({
            "label": f"Unterkunft: {hotel.name}",
            "point": [float(hotel.latitude), float(hotel.longitude)],
            "hotel": True,
            "inferred": False,
        } for hotel in hotel_options if hotel.latitude is not None and hotel.longitude is not None)
    purchases_enabled = module_active(request.user, "purchases")
    history = {}
    if purchases_enabled:
        from purchases.visit_history import visit_history
        history = visit_history(request.user, vacation=vacation)
    flights = vacation.flights.filter(owner=request.user).only(
        "vacation_id", "day", "number", "origin", "destination",
    ).order_by("day", "started_at", "pk") if timeline_enabled else []
    comments = list(own_comments.prefetch_related("shares__recipient").order_by(F("day").asc(nulls_first=True), "pk"))
    visible = list(visible_comments(vacation, request.user))
    common = list(vacation.shared_texts.filter(day__isnull=False).order_by("kind", "pk"))
    assignments = linked_tracks(vacation, request.user) if tracks_enabled else []
    return render(request, "vacations/detail.html", {
        "quick": QuickLinkForm(),
        **trip_days(vacation, request.GET, [*common, *visible], assignments, flights, history,
                    timeline_enabled=timeline_enabled),
        "trip_note": next((item.text for item in comments if item.day is None), ""),
        "vacation": vacation,
        "stays": stays,
        "purchases_enabled": purchases_enabled,
        **history,
        "flights": flights,
        "base": base,
        "hotel_options": hotel_options,
        "hotel_error": hotel_error,
        "hotel_data": hotel_data,
        "comment_form": comment_form,
        "edit_comment": comment,
        "comments": comments,
        "trip_shares": vacation.shares.select_related("recipient").order_by("recipient__username"),
        "photo_form": photo_form,
        "photos": photos,
        "cover_photo_id": cover_photo_id,
        "can_upload_photo": len(photos) < VacationPhoto.MAX_PHOTOS,
        "stop_form": stop_form,
        "edit_stop": edit_stop,
        "stops": stops,
        "inferred": inferred,
        "markers": markers,
        "track_assignments": assignments,
        "timeline": timeline,
        "timeline_limited": timeline_limited,
        "timeline_boundary_paths": timeline_boundary_paths,
        "journey_hidden": journey_hidden,
        "journey_available": extra_paths or bool(flights),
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
