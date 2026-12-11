"""Current electricity figures from the ENTSO-E Transparency Platform."""
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone as datetime_timezone
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
from math import isfinite
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

from django.conf import settings
from django.utils import timezone

from .energy import snapshots
from .models import EnergySnapshot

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
API_TIMEOUT_SECONDS = 15
MAX_AGE = timedelta(hours=48)
PRICE_HISTORY = timedelta(hours=24)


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
    utc_hour = now.astimezone(datetime_timezone.utc).replace(minute=0, second=0, microsecond=0)
    if dataset == "price":
        start = utc_hour - PRICE_HISTORY
        # Published prices may cover the remainder of today and all of tomorrow.
        local_midnight = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
        end = (local_midnight + timedelta(days=2)).astimezone(datetime_timezone.utc)
    else:
        start = utc_hour - timedelta(hours=12)
        end = utc_hour + timedelta(hours=3)
    query = urlencode({
        **DATASETS[dataset],
        "periodStart": start.strftime("%Y%m%d%H%M"),
        "periodEnd": end.strftime("%Y%m%d%H%M"),
        "securityToken": token,
    })
    request = Request(f"{API_URL}?{query}", headers={"User-Agent": "rainer-app/1.0"})
    with build_opener(_NoRedirect()).open(request, timeout=API_TIMEOUT_SECONDS) as response:
        document = response.read(MAX_RESPONSE_BYTES + 1)
    if len(document) > MAX_RESPONSE_BYTES:
        raise ValueError("ENTSO-E response exceeds the size limit")
    return parse_market_document(document, dataset)


def _read_dataset(dataset, now, token):
    try:
        return _fetch_dataset(dataset, now, token)
    except (OSError, HTTPException, OverflowError, ValueError, ElementTree.ParseError):
        return []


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


def _retain_observations(observations, dataset, now):
    if dataset == "price":
        return [row for row in observations if row[2] > now - PRICE_HISTORY]
    latest = _latest_rows(observations, dataset, now)
    return [
        (code, row["start"], row["end"], row["value"])
        for code, row in latest.items()
    ] + [row for row in observations if row[2] > now]


def refresh_electricity(now):
    token = settings.ENTSOE_API_TOKEN
    if not token:
        return 0
    updated = 0
    with ThreadPoolExecutor(max_workers=3) as executor:
        requests = {dataset: executor.submit(_read_dataset, dataset, now, token) for dataset in DATASETS}
        for dataset, request in requests.items():
            observations = _retain_observations(request.result(), dataset, now)
            if observations:
                EnergySnapshot.objects.update_or_create(
                    source=f"entsoe:{dataset}",
                    defaults={"data": observations},
                )
                updated += 1
    return updated


def _decode_observations(rows):
    if not isinstance(rows, list):
        return
    for row in rows:
        if not isinstance(row, list) or len(row) != 4 or not isinstance(row[0], str):
            continue
        code, start, end, value = row
        try:
            start, end, value = _instant(start), _instant(end), Decimal(value)
            finite = value.is_finite() and isfinite(float(value))
        except (TypeError, ValueError, OverflowError, InvalidOperation):
            continue
        if start < end and finite:
            yield code, start, end, value


def _price_outlook(prices, now):
    end = now + timedelta(hours=24)
    intervals = {}
    for _, start, stop, value in prices:
        begin, finish = max(start, now), min(stop, end)
        if begin < finish:
            intervals.setdefault((begin, finish), value)

    chart_points = []
    gaps = False
    covered_until = now
    for (begin, finish), value in sorted(intervals.items()):
        gaps = gaps or begin > covered_until
        covered_until = max(covered_until, finish)
        chart_points.append({
            "start": begin.isoformat(),
            "end": finish.isoformat(),
            "value": float(value),
        })
    return {
        "points": chart_points,
        "start": now.isoformat(),
        "end": end.isoformat(),
        "has_gaps": gaps or covered_until < end,
    }


def _electricity_data(now):
    """Use one snapshot and one clock for the current figures and their chart."""
    data = {"configured": bool(settings.ENTSOE_API_TOKEN), "source_url": SOURCE_URL}
    if not data["configured"]:
        return data, [], False
    stored = snapshots([f"entsoe:{dataset}" for dataset in DATASETS], since=now - MAX_AGE)
    raw_prices = stored.get("entsoe:price", [])
    prices = list(_decode_observations(raw_prices))
    generation = _latest_rows(_decode_observations(stored.get("entsoe:generation")), "generation", now)
    data.update(
        pending=not stored,
        load=_latest_rows(_decode_observations(stored.get("entsoe:load")), "load", now).get(""),
        price=_latest_rows(prices, "price", now).get(""),
        generation=[{"label": PRODUCTION_TYPES.get(code, code), **row} for code, row in sorted(generation.items())],
    )
    return data, prices, bool(raw_prices)


def electricity_dashboard(*, include_outlook=False):
    now = timezone.now()
    data, prices, _ = _electricity_data(now)
    if include_outlook and data["configured"]:
        data["outlook"] = _price_outlook(prices, now)
    return data


def electricity_price_history():
    now = timezone.now()
    data, prices, has_prices = _electricity_data(now)
    intervals = {}
    for _, start, end, value in prices:
        if end > now - PRICE_HISTORY:
            intervals.setdefault((start, end), value)
    history = [
        {"start": start, "end": end, "value": value, "future": start > now}
        for (start, end), value in sorted(intervals.items())
    ]
    return {
        "data": data,
        "configured": data["configured"],
        "source_url": data["source_url"],
        "pending": not has_prices,
        "price_history": history,
        "chart_points": [
            {**row, "start": row["start"].isoformat(), "end": row["end"].isoformat(), "value": float(row["value"])}
            for row in history
        ],
        "history_start": history[0]["start"] if history else None,
        "history_end": history[-1]["end"] if history else None,
    }
