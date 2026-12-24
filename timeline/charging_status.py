"""Opt-in lookup by public charging site, never by driver position."""
import json
import re
from collections import Counter
from datetime import datetime
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .ev_models import ChargingSite, DrivePlan
from .ev_routing import NoRedirect, meters

BASE = "https://api.mobidata-bw.de/ocpdb/api/public/"


def fetch(path):
    with build_opener(ProxyHandler({}), NoRedirect()).open(BASE + path, timeout=8) as response:
        raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError
    return json.loads(raw)["items"]


def operator(value):
    name = re.sub(r"\b(gmbh|ag|co|kg|se|mbh)\b|[^a-z0-9]", "", value.lower())
    return {"deewe": "ewego", "deioy": "ionity"}.get(name, name)


def lookup(site):
    sources = cache.get_or_set("ocpdb-sources-v1", lambda: fetch("v1/sources"), 60)
    query = urlencode(dict(lat=site.latitude, lon=site.longitude, radius=60,
                           exclude_source_uid="bnetza_api", limit=10))
    places = fetch("ocpi/2.2/locations?" + query)
    matches = []
    for place in places:
        coords = place["coordinates"]
        if (place.get("publish") and operator(site.operator)
                and operator(place["operator"]["name"]) == operator(site.operator)
                and meters((site.latitude, site.longitude),
                           (float(coords["latitude"]), float(coords["longitude"]))) <= 60):
            matches.append(place)
    if len(matches) != 1:
        return {}
    place = matches[0]
    source = next((s for s in sources if s["uid"] == place["source"]), None)
    if not source or source["realtime_status"] != "ACTIVE" or not source["realtime_data_updated_at"]:
        return {}
    stamp = datetime.fromisoformat(source["realtime_data_updated_at"])
    if not -60 <= (timezone.now() - stamp).total_seconds() <= 900:
        return {}
    statuses = {"AVAILABLE": "frei", "CHARGING": "lädt", "OCCUPIED": "belegt",
                "RESERVED": "reserviert", "OUTOFORDER": "defekt", "INOPERATIVE": "außer Betrieb",
                "BLOCKED": "blockiert"}
    counts = Counter(statuses.get(e["status"], "unbekannt") for e in place["evses"]
                     if e.get("presence") == "PRESENT" and e["status"] != "REMOVED")
    if not counts or set(counts) == {"unbekannt"}:
        return {}
    return {"counts": counts, "timestamp": stamp.isoformat(),
            "provider": source.get("attribution_contributor") or source["name"],
            "license": source.get("attribution_license") or "dl-de/by-2-0"}


@login_required
@require_POST
@never_cache
def status(request):
    payload = DrivePlan.objects.filter(owner=request.account).values_list("payload", flat=True).first()
    if not payload or not request.POST.get("created") or request.POST["created"] != payload.get("created_at"):
        return JsonResponse({}, status=409)
    try:
        index = int(request.POST.get("index", ""))
        if index < 0:
            raise ValueError
        stop = payload["stops"][index]
    except (ValueError, IndexError):
        return JsonResponse({}, status=400)
    site = ChargingSite.objects.filter(latitude=stop["lat"], longitude=stop["lon"],
                                       operator=stop["operator"]).first()
    if not site:
        return JsonResponse({})
    try:
        key = f"ocpdb-site-v1-{site.pk}-{site.data_date}"
        return JsonResponse(cache.get_or_set(key, lambda: lookup(site), 45))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return JsonResponse({}, status=503)
