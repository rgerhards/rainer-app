"""Current electricity figures from the ENTSO-E Transparency Platform."""
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone as datetime_timezone
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

API_URL = "https://web-api.tp.entsoe.eu/api"
SOURCE_URL = "https://transparency.entsoe.eu/"
GERMANY = "10Y1001A1001A83F"
GERMANY_LUXEMBOURG = "10Y1001A1001A82H"
DATASETS = {
    "load": {"documentType": "A65", "processType": "A16", "outBiddingZone_Domain": GERMANY},
    "generation": {"documentType": "A75", "processType": "A16", "in_Domain": GERMANY},
    "price": {
        "documentType": "A44", "contract_MarketAgreement.type": "A01",
        "in_Domain": GERMANY_LUXEMBOURG, "out_Domain": GERMANY_LUXEMBOURG,
    },
}
PRODUCTION_TYPES = {
    "B01": "Biomasse",
    "B02": "Braunkohle",
    "B03": "Kohlegas",
    "B04": "Erdgas",
    "B05": "Steinkohle",
    "B06": "Mineralöl",
    "B07": "Ölschiefer",
    "B08": "Torf",
    "B09": "Geothermie",
    "B10": "Pumpspeicher",
    "B11": "Laufwasser",
    "B12": "Speicherwasser",
    "B13": "Meeresenergie",
    "B14": "Kernenergie",
    "B15": "Sonstige erneuerbare Energien",
    "B16": "Solar",
    "B17": "Abfall",
    "B18": "Wind auf See",
    "B19": "Wind an Land",
    "B20": "Sonstige",
    "B25": "Energiespeicher",
}
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
# The Transparency Platform can take several seconds for a fresh query.  Keep
# the page responsive through the cache, but allow a cold request enough time
# to complete on the production network.
API_TIMEOUT_SECONDS = 15


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _instant(value):
    instant = datetime.fromisoformat(value)
    if instant.tzinfo is None:
        raise ValueError("ENTSO-E timestamp has no timezone")
    return instant.astimezone(datetime_timezone.utc)


def _intervals(period, field, variable_blocks):
    start = _instant(period.findtext("{*}timeInterval/{*}start", ""))
    end = _instant(period.findtext("{*}timeInterval/{*}end", ""))
    resolution = re.fullmatch(r"PT(?:(\d{1,2})H)?(?:(\d{1,2})M)?", period.findtext("{*}resolution", ""))
    if not resolution:
        return
    step = timedelta(hours=int(resolution[1] or 0), minutes=int(resolution[2] or 0))
    if step <= timedelta() or end <= start or end - start > timedelta(days=3):
        return
    points = {}
    for point in period.findall("{*}Point"):
        position = int(point.findtext("{*}position", "0"))
        if 1 <= position <= (end - start) // step:
            try:
                value = Decimal(point.findtext(f"{{*}}{field}", ""))
            except InvalidOperation:
                value = None
            points[position] = value if value is not None and value.is_finite() else None
    positions = sorted(points)
    for index, position in enumerate(positions):
        if points[position] is None:
            continue
        interval_start = start + (position - 1) * step
        block_end = interval_start + step
        if variable_blocks:
            block_end = start + (positions[index + 1] - 1) * step if index + 1 < len(positions) else end
        while interval_start + step <= block_end:
            yield interval_start, interval_start + step, points[position]
            interval_start += step


def parse_market_document(content, dataset):
    # The market documents use UTF-8 XML and do not require a document type declaration.
    xml = content.decode("utf-8-sig")
    if "<!DOCTYPE" in xml:
        raise ValueError("Unexpected ENTSO-E document type declaration")
    root = ElementTree.fromstring(xml)
    if root.tag.endswith("Acknowledgement_MarketDocument"):
        return []
    price = dataset == "price"
    observations = []
    for series in root.findall("{*}TimeSeries"):
        if series.findtext("{*}cancelledTS") == "A01":
            continue
        if price:
            if series.findtext("{*}contract_MarketAgreement.type", "A01") != "A01":
                continue
            if (series.findtext("{*}currency_Unit.name"), series.findtext("{*}price_Measure_Unit.name")) != ("EUR", "MWH"):
                continue
        elif series.findtext("{*}quantity_Measure_Unit.name") != "MAW":
            continue
        production_code = ""
        if dataset == "generation":
            # A separate ENTSO-E series may report electricity consumed by storage.
            if series.find("{*}outBiddingZone_Domain.mRID") is not None:
                continue
            production_code = series.findtext("{*}MktPSRType/{*}psrType", "")
            if not production_code:
                continue
        curve = series.findtext("{*}curveType", "A01")
        if curve not in {"A01", "A03"}:
            continue
        for period in series.findall("{*}Period"):
            field = "price.amount" if price else "quantity"
            observations.extend(
                (production_code, start, end, value)
                for start, end, value in _intervals(period, field, curve == "A03")
            )
    return observations


def _fetch_dataset(dataset, now, token):
    rounded = now.astimezone(datetime_timezone.utc).replace(minute=0, second=0, microsecond=0)
    query = urlencode({
        **DATASETS[dataset],
        "periodStart": (rounded - timedelta(hours=12)).strftime("%Y%m%d%H%M"),
        "periodEnd": (rounded + timedelta(hours=3)).strftime("%Y%m%d%H%M"),
        "securityToken": token,
    })
    request = Request(f"{API_URL}?{query}", headers={"User-Agent": "rainer-app/1.0"})
    with build_opener(_NoRedirect()).open(request, timeout=API_TIMEOUT_SECONDS) as response:
        document = response.read(MAX_RESPONSE_BYTES + 1)
    if len(document) > MAX_RESPONSE_BYTES:
        raise ValueError("ENTSO-E response exceeds the size limit")
    return parse_market_document(document, dataset)


def _cached_dataset(dataset, now, token):
    key = f"entsoe:{dataset}"
    observations = cache.get(key)
    if observations is not None:
        return observations
    try:
        observations = _fetch_dataset(dataset, now, token)
    except (OSError, HTTPException, ValueError, ElementTree.ParseError):
        observations = []
    if observations:
        cache.set(f"{key}:last", observations, timeout=48 * 60 * 60)
        cache.set(key, observations, timeout=5 * 60)
    else:
        observations = cache.get(f"{key}:last") or []
        cache.set(key, observations, timeout=60)
    return observations


def _latest_rows(observations, dataset, now):
    rows = {}
    for code, start, end, value in observations:
        if dataset == "price" and not start <= now < end:
            continue
        if dataset != "price" and end > now:
            continue
        if code not in rows or (end, start) > (rows[code]["end"], rows[code]["start"]):
            rows[code] = {"start": start, "end": end, "value": value}
    for row in rows.values():
        row["stale"] = dataset != "price" and now - row["end"] > timedelta(hours=3)
    return rows


def electricity_dashboard():
    token = settings.ENTSOE_API_TOKEN
    data = {"configured": bool(token), "source_url": SOURCE_URL}
    if not token:
        return data
    now = timezone.now()
    with ThreadPoolExecutor(max_workers=3) as executor:
        requests = {dataset: executor.submit(_cached_dataset, dataset, now, token) for dataset in DATASETS}
        results = {dataset: _latest_rows(request.result(), dataset, now) for dataset, request in requests.items()}
    return {
        **data,
        "load": results["load"].get(""),
        "price": results["price"].get(""),
        "generation": [
            {"label": PRODUCTION_TYPES.get(code, code), **row}
            for code, row in sorted(results["generation"].items())
        ],
    }
