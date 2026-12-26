"""Read-only search of locally staged aircraft traces, without sharing account data."""

import json
import re
from bisect import bisect_left
from datetime import datetime
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from timeline.flight_import import trace_bytes
from timeline.models import TimelinePoint
from tracks.gpx import distance_between


def candidate(raw, fixes):
    data = json.loads(raw)
    if not re.fullmatch(r"[a-fA-F0-9]{6}", data["icao"]):
        return None
    base = float(data["timestamp"])
    matches = {}
    calls = set()
    for row in data["trace"]:
        instant = base + float(row[0])
        if not fixes[0][0] - 90 <= instant <= fixes[-1][0] + 90:
            continue
        lat, lon = float(row[1]), float(row[2])
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        if isinstance(row[8], dict):
            call = str(row[8].get("flight", "")).strip()
            if re.fullmatch("[A-Z0-9]{2,8}", call):
                calls.add(call)
        i = bisect_left(fixes, (instant - 90,))
        while i < len(fixes) and fixes[i][0] <= instant + 90:
            timestamp, x, y = fixes[i]
            if abs(lat - x) < .03 and distance_between((lat, lon), (x, y)) <= 3000:
                matches[timestamp] = (lat, lon)
            i += 1
    if (len(matches) >= 3 and max(matches) - min(matches) >= 600
            and distance_between(matches[min(matches)], matches[max(matches)]) >= 50000):
        return {"icao": data["icao"], "callsigns": sorted(calls), "matches": len(matches)}


def instant(value):
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError
    return stamp


class Command(BaseCommand):
    help = "Sucht mögliche Flüge in lokalen adsb.lol-Einzelspuren. Speichert keine Daten."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("directory", type=Path)
        parser.add_argument("--start", required=True, type=instant)
        parser.add_argument("--end", required=True, type=instant)

    def handle(self, *args, **options):
        start, end = options["start"], options["end"]
        folder = options["directory"]
        owner = get_user_model().objects.filter(
            username=options["username"], is_active=True, account__emergency=False,
        ).first()
        if owner is None or not folder.is_dir() or not 0 < (end - start).total_seconds() <= 86400:
            raise CommandError("Konto, Verzeichnis oder Zeitraum ungültig.")
        points = TimelinePoint.objects.filter(
            record__owner=owner, record__kind="timelinePath", observed_at__range=(start, end),
        ).order_by("observed_at").values_list("observed_at", "latitude", "longitude")
        fixes = [(stamp.timestamp(), lat, lon) for stamp, lat, lon in points]
        if len(fixes) < 3:
            raise CommandError("Zu wenige Google-Wegpunkte im Zeitfenster.")
        results = []
        skipped = checked = 0
        for path in folder.rglob("*.json*"):
            if path.is_symlink() or not path.is_file() or not path.name.endswith((".json", ".json.gz")):
                continue
            try:
                with path.open("rb") as source:
                    match = candidate(trace_bytes(source), fixes)
            except (OSError, EOFError, ValueError, TypeError, KeyError, IndexError, OverflowError,
                    RecursionError):
                skipped += 1
                continue
            checked += 1
            if match:
                results.append(match)
        results.sort(key=lambda result: (-result["matches"], result["icao"]))
        self.stdout.write(json.dumps({"checked": checked, "skipped": skipped, "candidates": results}))
