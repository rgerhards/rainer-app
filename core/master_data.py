"""One directory, with all edits delegated to the owning modules."""
from django.apps import apps
from django.contrib.auth.decorators import login_required
from django.db.models import Max, Q
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from .modules import active_modules, has_directory


def _entry(icon, name, description, view, *args):
    return {"icon": icon, "name": name, "description": description, "url": reverse(view, args=args)}


@sensitive_variables()
def _places(owner, keys, term):
    today = timezone.localdate()
    if "vacations" in keys:
        from vacations.models import Accommodation, Vacation

        hotels = Accommodation.objects.filter(owner=owner)
        if term:
            hotels = hotels.filter(Q(name__icontains=term) | Q(location__icontains=term))
        else:
            hotels = hotels.annotate(last=Max("stays__vacation__start_date", filter=Q(
                stays__vacation__source__owner=owner, stays__vacation__start_date__lte=today,
                stays__vacation__status__in=(Vacation.Status.CONFIRMED, Vacation.Status.PENDING),
            ))).filter(last__isnull=False).order_by("-last", "pk")
        for hotel in hotels.defer("thumbnail")[:31 if term else 4]:
            yield dict(_entry("bed", hotel.name, hotel.location or "Unterkunft",
                              "vacations:accommodation", hotel.pk), date=getattr(hotel, "last", None))
    if "purchases" in keys:
        from purchases.models import Receipt, Restaurant

        restaurants = Restaurant.objects.filter(owner=owner)
        if term:
            restaurants = restaurants.filter(Q(name__icontains=term) | Q(address__icontains=term))
        else:
            # Separate queries avoid multiplying visits by receipts for popular restaurants.
            recent = {}
            for field, criteria in (
                ("visits__day", Q(visits__day__lte=today)),
                ("receipts__purchase_date", Q(receipts__owner=owner, receipts__purchase_date__lte=today,
                                              receipts__status=Receipt.Status.CONFIRMED)),
            ):
                rows = restaurants.filter(criteria).annotate(last=Max(field)).order_by("-last", "pk")[:4]
                for row in rows:
                    if row.pk not in recent or recent[row.pk].last < row.last:
                        recent[row.pk] = row
            restaurants = list(recent.values())
        for item in restaurants[:31]:
            yield dict(_entry("lunch", item.name, item.address or "Restaurant",
                              "purchases:restaurant_edit", item.pk), date=getattr(item, "last", None))


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@sensitive_post_parameters()
@sensitive_variables()
def master_data(request):
    keys = {module.key for module in active_modules(request.user)}
    if not has_directory(keys) or request.account.emergency:
        raise Http404
    term = request.POST.get("suche", "").strip()[:100]
    places, other = [], []
    results = list(_places(request.user, keys, term))
    if "vacations" in keys:
        places.append(_entry("bed", "Unterkünfte", "Hotels, Pensionen und Ferienwohnungen", "vacations:accommodations"))
    if "purchases" in keys:
        places.append(_entry("lunch", "Restaurants", "Kontakte und besuchte Lokale", "purchases:restaurants"))
    if "timeline" in keys and apps.is_installed("lunch"):
        places.append(_entry("wifi", "Bekannte Orte", "WLANs und Standortbereiche", "timeline:wifi_places"))
        other.append(_entry("car", "Eigene Fahrzeuge", "Bezeichnungen und Zuordnung", "timeline:vehicles"))
        if term:
            from lunch.vehicles import read_vehicles
            from lunch.wifi_places import read_places

            seen = set()
            for item in read_places(request.account)[1]:
                if item["poi"] not in seen and term.casefold() in item["name"].casefold():
                    results.append(_entry("wifi", item["name"], "Bekannter Ort", "timeline:wifi_place_edit", item["poi"]))
                    seen.add(item["poi"])
            for item in read_vehicles(request.account)[1]:
                if term.casefold() in item["name"].casefold():
                    results.append(_entry("car", item["name"], "Fahrzeug", "timeline:vehicle_edit", item["tag"]))
    if "water" in keys:
        other.append(_entry("water", "Wasserzähler", "Zähler und Einbauzeiten", "water:meters"))
        if term:
            from water.models import WaterMeter

            for meter in WaterMeter.objects.filter(owner=request.user, number__icontains=term).only("number")[:31]:
                results.append(_entry("water", meter.number, "Wasserzähler", "water:meters"))
    if term:
        results.sort(key=lambda row: row["name"].casefold())
    else:
        results.sort(key=lambda row: row["date"], reverse=True)
    return render(request, "core/master_data.html", {
        "groups": [("Orte und Adressen", places), ("Fahrzeuge und Geräte", other)],
        "results": results[:30 if term else 4], "limited": len(results) > 30, "term": term,
    })
