"""German gas storage levels from GIE AGSI and the Bundesnetzagentur."""
import calendar
import csv
import io
import json
import os
import re
from datetime import date, timedelta
from http.client import HTTPException
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.utils import timezone

from .energy import snapshots
from .models import EnergySnapshot

SOURCE_URL = "https://www.bundesnetzagentur.de/870304"
CSV_URL = "https://www.bundesnetzagentur.de/SiteGlobals/Functions/SVG/_functions/csv_export.html?id=870304&view=renderCSV"
AGSI_API_URL = "https://agsi.gie.eu/api"
AGSI_SOURCE = {"source_name": "GIE AGSI", "source_url": "https://agsi.gie.eu/data-overview/DE"}
CSV_SOURCE = {"source_name": "Bundesnetzagentur · GIE AGSI", "source_url": SOURCE_URL}
MAX_RESPONSE_BYTES = 256 * 1024
SNAPSHOT = "gas_storage"
REFRESH_INTERVAL = timedelta(hours=1)
MAX_AGE = timedelta(days=30)


def _storage_series(points):
    if not points:
        raise ValueError("No valid storage observations")
    latest = max(points)
    # Use calendar months, so the display is consistent around month boundaries.
    month_index = latest.year * 12 + latest.month - 1 - 2
    year, month = divmod(month_index, 12)
    start = date(year, month + 1, min(latest.day, calendar.monthrange(year, month + 1)[1]))
    series = [{"date": day.isoformat(), "value": points[day]} for day in sorted(points) if start <= day <= latest]
    return {"latest": {"date": latest, "value": points[latest]}, "series": series}


def parse_storage_csv(content, today):
    rows = csv.reader(io.StringIO(content), delimiter=";")
    header = next(rows)
    periods = []
    for index, label in enumerate(header[1:], 1):
        match = re.fullmatch(r"\s*04/(\d{4})-03/(\d{4})\s*", label)
        if match and int(match[2]) == int(match[1]) + 1:
            periods.append((index, int(match[1])))
    if not periods:
        raise ValueError("Unrecognized storage data periods")
    points = {}
    for row in rows:
        if not row:
            continue
        match = re.fullmatch(r"\s*(\d{2})\.(\d{2})\.\s*", row[0])
        if not match:
            continue
        day, month = map(int, match.groups())
        for index, start_year in periods:
            if index >= len(row) or not row[index].strip():
                continue
            try:
                observed = date(start_year + (month < 4), month, day)
                value = float(row[index].strip().replace(",", "."))
            except ValueError:
                continue
            if 0 <= value <= 110 and observed <= today:
                points[observed] = value
    return _storage_series(points)


def _read_storage(request):
    with urlopen(request, timeout=4) as response:
        content = response.read(MAX_RESPONSE_BYTES + 1)
    if len(content) > MAX_RESPONSE_BYTES:
        raise ValueError("Storage data too large")
    return content.decode("utf-8-sig")


def _read_agsi(api_key, today):
    start = today - timedelta(days=75)
    query = urlencode({"country": "de", "from": start, "to": today, "size": 100})
    request = Request(f"{AGSI_API_URL}?{query}", headers={"Accept": "application/json", "User-Agent": "rainer-app/1.0"})
    # Only the original request may carry the API credential.
    request.add_unredirected_header("X-Key", api_key)
    payload = json.loads(_read_storage(request))
    if not isinstance(payload, dict) or payload.get("error") or not isinstance(payload.get("data"), list):
        raise ValueError("Invalid AGSI response")
    points = {}
    for row in payload["data"]:
        if not isinstance(row, dict) or row.get("status") == "N":
            continue
        try:
            observed = date.fromisoformat(row["gasDayStart"])
            value = float(row["full"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if 0 <= value <= 110 and start <= observed <= today:
            points[observed] = value
    return {**_storage_series(points), **AGSI_SOURCE}


def _read_bundesnetzagentur(today):
    request = Request(CSV_URL, headers={"User-Agent": "rainer-app/1.0"})
    return {**parse_storage_csv(_read_storage(request), today), **CSV_SOURCE}


def _refresh_storage(today, api_key):
    preferred = None
    if api_key:
        try:
            preferred = _read_agsi(api_key, today)
        except (OSError, HTTPException, ValueError, RecursionError):
            pass
        if preferred and today - preferred["latest"]["date"] <= timedelta(days=1):
            return preferred

    try:
        fallback = _read_bundesnetzagentur(today)
    except (OSError, HTTPException, ValueError, StopIteration, csv.Error):
        fallback = None
    if fallback and (not preferred or fallback["latest"]["date"] > preferred["latest"]["date"]):
        return fallback
    return preferred


def _snapshot_latest(data):
    try:
        latest = data["latest"]
        observed = date.fromisoformat(latest["date"])
        value = latest["value"]
    except (KeyError, ValueError, TypeError):
        return None
    if isinstance(value, (int, float)) and 0 <= value <= 110:
        return {"date": observed, "value": value}
    return None


def refresh_gas_storage(now, *, force=False):
    last = EnergySnapshot.objects.filter(source=SNAPSHOT).first()
    last_latest = _snapshot_latest(last.data) if last else None
    if last_latest and not force and now - last.updated_at < REFRESH_INTERVAL:
        return True
    new = _refresh_storage(timezone.localdate(now), os.environ.get("AGSI_API_KEY", "").strip())
    if not new:
        return False
    if last_latest and last_latest["date"] > new["latest"]["date"]:
        return False
    EnergySnapshot.objects.update_or_create(source=SNAPSHOT, defaults={"data": new})
    return True


def storage_dashboard(today=None):
    today = today or timezone.localdate()
    result = snapshots([SNAPSHOT], since=timezone.now() - MAX_AGE).get(SNAPSHOT, {})
    latest = _snapshot_latest(result)
    source = AGSI_SOURCE if latest and result.get("source_name") == AGSI_SOURCE["source_name"] else CSV_SOURCE
    series = result.get("series") if latest else []
    return {
        **source, "series": series if isinstance(series, list) else [],
        "latest": latest, "pending": not latest,
        "stale": bool(latest and today - latest["date"] > timedelta(days=3)),
    }
