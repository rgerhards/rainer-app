import re
from hashlib import sha256
from io import BytesIO

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe
from PIL import Image

from core.images import MAX_UPLOAD_BYTES, normalize_photo
from core.modules import module_active
from .forms import VacationChoiceField
from .models import Accommodation, InvoiceItem, LodgingInvoice, Stay, Vacation
from .prices import item_history, price_history
from .stay_map import stay_map, stay_map_with_health


class StayForm(forms.Form):
    apartment = forms.CharField(
        label="Wohnung oder Zimmerkategorie (optional)", max_length=160, required=False,
        widget=forms.TextInput(attrs={"list": "apartments"}),
        help_text="Jede Wohnung hat ihren eigenen Preisvergleich. Gleiche Wohnung immer gleich benennen.",
    )
    existing = forms.ModelChoiceField(
        label="Bekannte Unterkunft", queryset=Accommodation.objects.none(), required=False,
        empty_label="Neue Unterkunft anlegen",
    )
    name = forms.CharField(label="Name der neuen Unterkunft", max_length=180, required=False)
    location = forms.CharField(
        label="Ort der neuen Unterkunft", max_length=200, required=False,
        help_text="Für den Kurtaxenvergleich den Ort immer gleich schreiben.",
    )

    def clean(self):
        data = super().clean()
        if not data.get("existing") and not data.get("name"):
            self.add_error("name", "Wähle eine Unterkunft aus oder gib einen Namen ein.")
        return data


class InvoiceForm(forms.ModelForm):
    original = forms.FileField(
        label="Originalscan (PDF, JPEG oder PNG, bis 12 MB)", required=False,
        widget=forms.FileInput(attrs={"accept": "application/pdf,image/jpeg,image/png"}),
    )
    transcription = forms.FileField(label="Alternativ eine Textdatei laden (UTF-8)", required=False)

    class Meta:
        model = LodgingInvoice
        fields = ["original", "reference", "arrival", "departure", "total", "currency", "lodging_amount",
                  "text", "transcription"]
        labels = {
            "reference": "Rechnungsnummer (optional)", "arrival": "Anreise", "departure": "Abreise",
            "total": "Rechnungsbetrag", "currency": "Währung", "lodging_amount": "Übernachtungen gesamt (optional)",
            "text": "Rechnungstext (optional)",
        }
        help_texts = {
            "lodging_amount": "Für den Preisvergleich nur die Unterkunft ohne Nebenkosten eintragen.",
            "text": "Erkannten Text hier einfügen oder später ergänzen.",
        }
        widgets = {
            key: forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}) for key in ("arrival", "departure")
        }
        localized_fields = ["total", "lodging_amount"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            del self.fields["original"]
        else:
            self.fields["original"].required = True
        self.fields["text"].strip = False
        self.fields["text"].max_length = 250000

    def clean_original(self):
        upload = self.cleaned_data["original"]
        if upload.size > MAX_UPLOAD_BYTES:
            raise forms.ValidationError("Der Scan darf höchstens 12 MB groß sein.")
        raw = upload.read()
        if raw.startswith(b"%PDF-") and b"%%EOF" in raw[-1024:]:
            suffix = "pdf"
        else:
            try:
                with Image.open(BytesIO(raw), formats=("JPEG", "PNG")) as image:
                    suffix = "jpg" if image.format == "JPEG" else "png"
                    image.verify()
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
                raise forms.ValidationError("Bitte eine PDF-, JPEG- oder PNG-Datei auswählen.") from error
        self.instance.scan = raw
        self.instance.filename = f"Rechnung-{sha256(raw).hexdigest()[:12]}.{suffix}"
        self.instance.checksum = sha256(raw).hexdigest()
        return upload

    def clean_currency(self):
        return self.cleaned_data["currency"].upper()

    def clean(self):
        data = super().clean()
        file = data.get("transcription")
        if file:
            try:
                content = file.read(250001).decode("utf-8-sig")
                if file.size > 250000 or "\x00" in content or not content.strip():
                    raise ValueError
            except ValueError:
                self.add_error("transcription", "Bitte eine UTF-8-Textdatei bis 250 KB wählen.")
            else:
                if data.get("text") and data["text"].splitlines() != self.initial.get("text", "").splitlines():
                    self.add_error("transcription", "Bitte entweder den Text bearbeiten oder eine Datei wählen.")
                else:
                    data["text"] = content
        if len(data.get("text", "")) > 250000:
            self.add_error("text", "Bitte höchstens 250.000 Zeichen eingeben.")
        if data.get("arrival") and data.get("departure") and data["departure"] <= data["arrival"]:
            self.add_error("departure", "Die Abreise muss nach der Anreise liegen.")
        total, lodging = data.get("total"), data.get("lodging_amount")
        if total is not None and total < 0:
            self.add_error("total", "Der Betrag darf nicht negativ sein.")
        if lodging is not None and (lodging < 0 or (total is not None and lodging > total)):
            self.add_error("lodging_amount", "Bitte einen Betrag zwischen null und der Rechnungssumme eingeben.")
        return data


class ItemForm(forms.ModelForm):
    class Meta:
        model = InvoiceItem
        fields = ["description", "category", "amount", "quantity", "unit"]
        localized_fields = ["amount", "quantity"]
        labels = {
            "description": "Posten laut Rechnung", "category": "Kategorie", "amount": "Gesamtbetrag",
            "quantity": "Menge", "unit": "Einheit",
        }

    def clean_quantity(self):
        value = self.cleaned_data["quantity"]
        if value <= 0:
            raise forms.ValidationError("Die Menge muss größer als null sein.")
        return value


Items = forms.inlineformset_factory(LodgingInvoice, InvoiceItem, form=ItemForm, extra=1, max_num=100,
                                    validate_max=True, can_delete=True)


def owned_stays(user):
    return Stay.objects.filter(vacation__source__owner=user, accommodation__owner=user).select_related(
        "vacation", "accommodation",
    )


def _owned_houses(user):
    return Accommodation.objects.filter(owner=user)


def _profile_return(request, house):
    stay_id = request.GET.get("aufenthalt", "")
    if stay_id.isascii() and stay_id.isdecimal() and len(stay_id) <= 18:
        return owned_stays(request.user).filter(pk=stay_id, accommodation=house).first()
    return None


def _profile_url(house, stay=None):
    url = reverse("vacations:accommodation", args=[house.pk])
    return f"{url}?aufenthalt={stay.pk}" if stay else url


class ProfileForm(forms.ModelForm):
    whatsapp = forms.CharField(label="WhatsApp", max_length=40, required=False,
                               widget=forms.TextInput(attrs={"type": "tel", "placeholder": "+43 …"}),
                               help_text="Internationale Nummer mit Ländervorwahl, z. B. +43 oder 0043.")
    photo = forms.FileField(label="Foto", required=False, widget=forms.FileInput(
        attrs={"accept": "image/jpeg,image/png,image/webp"}),
        help_text="JPEG, PNG oder WebP bis 12 MB. Gespeichert wird nur das Vorschaubild.")
    remove_photo = forms.BooleanField(label="Foto entfernen", required=False)

    class Meta:
        model = Accommodation
        fields = ["contact", "website", "email", "phone", "whatsapp", "notes"]
        labels = {"contact": "Ansprechpartner", "website": "Website", "email": "E-Mail",
                  "phone": "Telefon", "notes": "Notizen zur Unterkunft"}
        widgets = {
            "phone": forms.TextInput(attrs={"type": "tel"}),
            "notes": forms.Textarea(attrs={"rows": 4}),
        }

    def clean_website(self):
        value = self.cleaned_data["website"]
        if value and not value.lower().startswith(("http://", "https://")):
            raise forms.ValidationError("Bitte eine HTTP- oder HTTPS-Adresse eingeben.")
        return value

    def clean_phone(self):
        value = self.cleaned_data["phone"]
        if value and (not re.fullmatch(r"\+?[0-9 ()/.-]+", value) or not any(c.isdigit() for c in value)):
            raise forms.ValidationError("Bitte eine Telefonnummer eingeben.")
        return value

    def clean_whatsapp(self):
        value = re.sub(r"[ ()/.-]", "", self.cleaned_data["whatsapp"])
        if not value:
            return ""
        if value.startswith("00"):
            value = "+" + value[2:]
        if not re.fullmatch(r"\+[1-9][0-9]{5,14}", value):
            raise forms.ValidationError("Bitte die WhatsApp-Nummer mit Ländervorwahl eingeben.")
        return value

    def clean_photo(self):
        upload = self.cleaned_data.get("photo")
        if upload:
            return normalize_photo(upload, max_edge=480, max_bytes=80000)[1]

    def clean(self):
        data = super().clean()
        if data.get("photo") and data.get("remove_photo"):
            self.add_error("photo", "Bitte das Foto entweder ersetzen oder entfernen.")
        return data


class HouseForm(ProfileForm):
    class Meta(ProfileForm.Meta):
        fields = ["name", "location", *ProfileForm.Meta.fields]
        labels = {**ProfileForm.Meta.labels, "name": "Name", "location": "Ort"}

    def clean(self):
        data = super().clean()
        if "name" in data and "location" in data and _owned_houses(self.instance.owner).filter(
            name=data["name"], location=data["location"],
        ).exclude(pk=self.instance.pk).exists():
            self.add_error("name", "Eine Unterkunft mit diesem Namen und Ort ist bereits gespeichert.")
        return data


class AssignHouseForm(forms.Form):
    vacation = VacationChoiceField(label="Reise", queryset=Vacation.objects.none())
    apartment = forms.CharField(label="Zimmer oder Wohnung", max_length=160, required=False)


class StayUnitForm(forms.ModelForm):
    class Meta:
        model = Stay
        fields = ["apartment"]
        labels = {"apartment": "Zimmer oder Wohnung"}


@login_required
@never_cache
@require_safe
def accommodations(request):
    houses = _owned_houses(request.user).defer("thumbnail")
    query = request.GET.get("suche", "").strip()[:200]
    if query:
        houses = houses.filter(Q(name__icontains=query) | Q(location__icontains=query))
    houses = houses.annotate(stay_count=Count("stays", filter=Q(stays__vacation__source__owner=request.user)))
    return render(request, "vacations/accommodations.html", {"houses": houses, "query": query})


@login_required
@never_cache
@require_safe
def accommodation(request, pk):
    house = get_object_or_404(_owned_houses(request.user), pk=pk)
    stays = owned_stays(request.user).filter(accommodation=house).defer("accommodation__thumbnail").annotate(
        invoice_count=Count("invoices"),
    ).order_by(F("vacation__start_date").desc(nulls_last=True), "-pk")
    return render(request, "vacations/accommodation.html", {
        "house": house, "stays": stays, "back_stay": _profile_return(request, house),
    })


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def accommodation_edit(request, pk=None):
    house = (get_object_or_404(_owned_houses(request.user), pk=pk) if pk is not None
             else Accommodation(owner=request.user, **{field: "" for field in ProfileForm.Meta.fields}))
    back_stay = _profile_return(request, house) if pk is not None else None
    form = HouseForm(request.POST, request.FILES, instance=house) if request.method == "POST" else HouseForm(instance=house)
    if request.method == "POST" and form.is_valid():
        if form.cleaned_data["photo"] or form.cleaned_data["remove_photo"]:
            house.thumbnail = form.cleaned_data["photo"]
        try:
            with transaction.atomic():
                fields = list(form.Meta.fields)
                if form.cleaned_data["photo"] or form.cleaned_data["remove_photo"]:
                    fields.append("thumbnail")
                house.save(update_fields=fields if pk is not None else None)
        except IntegrityError:
            form.add_error("name", "Eine Unterkunft mit diesem Namen und Ort ist bereits gespeichert.")
        else:
            messages.success(request, "Unterkunft gespeichert.")
            return redirect(_profile_url(house, back_stay))
    return render(request, "vacations/house_form.html", {"house": house, "form": form, "back_stay": back_stay})


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def accommodation_delete(request, pk):
    houses = _owned_houses(request.user)
    house = get_object_or_404(houses, pk=pk)
    if request.method == "POST":
        with transaction.atomic():
            house = get_object_or_404(houses.select_for_update(), pk=pk)
            if not house.stays.exists():
                house.delete()
                messages.success(request, "Unterkunft gelöscht.")
                return redirect("vacations:accommodations")
        messages.error(request, "Löse zuerst die Aufenthalte dieser Unterkunft.")
        return redirect("vacations:accommodation", pk)
    return render(request, "vacations/house_delete.html", {"house": house, "in_use": house.stays.exists()})


def _assign_stay(house, vacation, apartment):
    known = house.stays.filter(vacation__source__owner=house.owner_id, apartment__iexact=apartment).first()
    stay, _ = Stay.objects.get_or_create(
        vacation=vacation, accommodation=house, apartment=known.apartment if known else apartment,
    )
    return stay


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def accommodation_assign(request, pk):
    houses = _owned_houses(request.user)
    house = get_object_or_404(houses, pk=pk)
    form = AssignHouseForm(request.POST if request.method == "POST" else None)
    form.fields["vacation"].queryset = Vacation.objects.filter(source__owner=request.user).exclude(
        status=Vacation.Status.DUPLICATE,
    ).defer("notes").order_by(F("start_date").desc(nulls_last=True), "-pk")
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            house = get_object_or_404(houses.select_for_update(), pk=pk)
            stay = _assign_stay(house, form.cleaned_data["vacation"], form.cleaned_data["apartment"])
        return redirect("vacations:stay", stay.pk)
    return render(request, "vacations/house_assign.html", {"house": house, "form": form})


@login_required
@never_cache
@require_safe
def accommodation_image(request, pk):
    house = get_object_or_404(_owned_houses(request.user).only("thumbnail"), pk=pk)
    if not house.has_photo:
        raise Http404
    return FileResponse(BytesIO(bytes(house.thumbnail)), content_type="image/jpeg")


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def profile(request, pk):
    current = get_object_or_404(owned_stays(request.user), pk=pk)
    house = current.accommodation
    form = (ProfileForm(request.POST, request.FILES, instance=house)
            if request.method == "POST" else ProfileForm(instance=house))
    if request.method == "POST" and form.is_valid():
        fields = list(form.Meta.fields)
        if form.cleaned_data["photo"] or form.cleaned_data["remove_photo"]:
            house.thumbnail = form.cleaned_data["photo"]
            fields.append("thumbnail")
        house.save(update_fields=fields)
        messages.success(request, "Unterkunft gespeichert.")
        return redirect("vacations:stay", pk)
    return render(request, "vacations/profile.html", {"stay": current, "form": form})


@login_required
@never_cache
@require_safe
def accommodation_photo(request, pk):
    house = get_object_or_404(owned_stays(request.user), pk=pk).accommodation
    if not house.has_photo:
        raise Http404
    return FileResponse(BytesIO(bytes(house.thumbnail)), content_type="image/jpeg")


class AccommodationCoordinatesForm(forms.ModelForm):
    class Meta:
        model = Accommodation
        fields = ["latitude", "longitude"]
        labels = {"latitude": "Breitengrad", "longitude": "Längengrad"}
        widgets = {
            "latitude": forms.NumberInput(attrs={"min": -90, "max": 90}),
            "longitude": forms.NumberInput(attrs={"min": -180, "max": 180}),
        }

    def clean(self):
        data = super().clean()
        if "latitude" in data and "longitude" in data:
            if (data["latitude"] is None) != (data["longitude"] is None):
                missing = "latitude" if data["latitude"] is None else "longitude"
                self.add_error(missing, "Bitte beide Koordinaten angeben oder beide Felder leeren.")
            for name, maximum in (("latitude", 90), ("longitude", 180)):
                value = data.get(name)
                if value is not None and abs(value) > maximum:
                    self.add_error(name, f"Die Koordinate muss zwischen {-maximum} und {maximum} liegen.")
        return data


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def accommodation_map(request, pk):
    current = get_object_or_404(owned_stays(request.user), pk=pk)
    return _location(request, current.accommodation, reverse("vacations:stay", args=[current.pk]), stay=current)


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def accommodation_location(request, pk):
    house = get_object_or_404(_owned_houses(request.user), pk=pk)
    return _location(request, house, _profile_url(house, _profile_return(request, house)))


def _location(request, house, back, *, stay=None):
    form = AccommodationCoordinatesForm(
        request.POST if request.method == "POST" else None, instance=house,
    )
    if request.method == "POST" and form.is_valid():
        form.save(commit=False).save(update_fields=["latitude", "longitude"])
        messages.success(request, "Lage der Unterkunft gespeichert.")
        return redirect(back)
    return render(request, "vacations/accommodation_map.html", {"stay": stay, "house": house, "back": back, "form": form})


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def link(request, pk):
    vacation = get_object_or_404(Vacation, pk=pk, source__owner=request.user)
    form = StayForm(request.POST if request.method == "POST" else None, initial={"name": vacation.hotel})
    form.fields["existing"].queryset = Accommodation.objects.filter(owner=request.user)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        with transaction.atomic():
            accommodation = data["existing"]
            if not accommodation:
                accommodation, _ = Accommodation.objects.get_or_create(
                    owner=request.user, name=data["name"], location=data["location"],
                )
            accommodation = get_object_or_404(_owned_houses(request.user).select_for_update(), pk=accommodation.pk)
            stay = _assign_stay(accommodation, vacation, data["apartment"])
        return redirect("vacations:stay", stay.pk)
    return render(request, "vacations/link.html", {
        "vacation": vacation, "form": form,
        "units": owned_stays(request.user).exclude(apartment="").values_list("accommodation_id", "apartment").distinct(),
    })


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def stay(request, pk):
    current = get_object_or_404(owned_stays(request.user), pk=pk)
    accommodation = current.accommodation
    if request.method == "POST":
        with transaction.atomic():
            locked = get_object_or_404(Stay.objects.select_for_update(), pk=current.pk)
            if not locked.invoices.exists():
                locked.delete()
                return redirect("vacations:detail", current.vacation_id)
            messages.error(request, "Zu dieser Unterkunft liegen bereits Rechnungen für die Reise vor.")
    invoices = list(current.invoices.defer("scan").prefetch_related("items"))
    periods = {(bill.arrival, bill.departure) for bill in invoices}
    arrival = departure = None
    if len(periods) == 1:
        arrival, departure = periods.pop()
    elif not invoices and not current.vacation.stays.exclude(pk=current.pk).exists():
        arrival, departure = current.vacation.start_date, current.vacation.end_date
    return render(request, "vacations/stay.html", {
        "stay": current, "invoices": invoices,
        "others": owned_stays(request.user).filter(accommodation=accommodation).exclude(pk=pk),
        "prices": price_history(accommodation, current.apartment),
        "extras": item_history(accommodation, current.apartment),
        "map_data": stay_map(current, request.user),
        "health_tours_url": reverse("vacations:stay_tours", args=[current.pk]) if module_active(request.user, "health") else "",
        "journey_url": reverse(
            "vacations:journey", args=[current.vacation_id],
        ) if module_active(request.user, "timeline") else "",
        "arrival": arrival, "departure": departure,
        "nights": (departure - arrival).days if arrival and departure else None,
    })


@login_required
@never_cache
@require_safe
def stay_tours(request, pk):
    if not module_active(request.user, "health"):
        raise Http404
    current = get_object_or_404(owned_stays(request.user), pk=pk)
    # Keep private geometry outside the HTML navigation and image caches.
    return JsonResponse(stay_map_with_health(current, request.user))


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def stay_edit(request, pk):
    current = get_object_or_404(owned_stays(request.user), pk=pk)
    form = StayUnitForm(request.POST if request.method == "POST" else None, instance=current)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                get_object_or_404(_owned_houses(request.user).select_for_update(), pk=current.accommodation_id)
                others = owned_stays(request.user).filter(
                    vacation_id=current.vacation_id, accommodation_id=current.accommodation_id,
                    apartment__iexact=form.cleaned_data["apartment"],
                ).exclude(pk=pk)
                if others.exists():
                    form.add_error("apartment", "Dieses Zimmer ist der Reise bereits zugeordnet.")
                else:
                    get_object_or_404(Stay.objects.select_for_update(), pk=pk)
                    form.save(commit=False).save(update_fields=["apartment"])
                    messages.success(request, "Aufenthalt gespeichert.")
                    return redirect("vacations:stay", pk)
        except IntegrityError:
            form.add_error("apartment", "Dieses Zimmer ist der Reise bereits zugeordnet.")
    return render(request, "vacations/stay_form.html", {"stay": current, "form": form})


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def invoice(request, pk, invoice_pk=None):
    current = get_object_or_404(owned_stays(request.user), pk=pk)
    vacation = current.vacation
    bill = (get_object_or_404(current.invoices.defer("scan"), pk=invoice_pk) if invoice_pk is not None
            else LodgingInvoice(stay=current, arrival=vacation.start_date, departure=vacation.end_date))
    post = request.POST if request.method == "POST" else None
    form = InvoiceForm(post, request.FILES if post is not None else None, instance=bill)
    items = Items(post, instance=bill)
    if post is not None and form.is_valid() and items.is_valid():
        with transaction.atomic():
            get_object_or_404(Stay.objects.select_for_update(), pk=current.pk)
            if not bill.pk and current.invoices.filter(checksum=bill.checksum).exists():
                form.add_error("original", "Dieser Scan ist für diese Unterkunft und Reise bereits gespeichert.")
            else:
                form.save()
                items.save()
                messages.success(request, "Rechnung gespeichert.")
                return redirect("vacations:stay", pk)
    return render(request, "vacations/invoice.html", {"stay": current, "form": form, "items": items})


@login_required
@never_cache
@require_safe
def scan(request, pk):
    bill = get_object_or_404(LodgingInvoice, pk=pk, stay__in=owned_stays(request.user))
    if request.GET.get("view") == "pdf" and bill.filename.endswith(".pdf"):
        return FileResponse(BytesIO(bytes(bill.scan)), filename=bill.filename, content_type="application/pdf")
    return FileResponse(BytesIO(bytes(bill.scan)), as_attachment=True, filename=bill.filename,
                        content_type="application/octet-stream")
