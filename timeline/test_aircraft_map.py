import gzip
import json
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from accounts.models import Account
from .maps import mixed_day_map
from .models import Flight, TimelinePoint, TimelineRecord


START = datetime(2025, 6, 1, 10, tzinfo=timezone.utc)


class AircraftMapTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="traveller")
        self.other = get_user_model().objects.create_user(username="unrelated")
        for owner in (self.owner, self.other):
            Account.objects.create(user=owner)

    def test_map_splits_only_reception_gaps_and_keeps_flights_separate(self):
        for hour in (0, 3):
            start = START + timedelta(hours=hour)
            Flight.objects.create(
                owner=self.owner, day=START.date(), started_at=start, ended_at=start + timedelta(seconds=121),
                samples=[[start.timestamp() + n, 40, lon, 1000, 220] for n, lon in [(0, 1), (60, 2), (121, 3)]],
                icao="123abc", provider="adsb.lol",
            )
        segments, limited, sources = mixed_day_map(self.owner, START.date())
        self.assertFalse(limited)
        self.assertEqual(segments, [[[40, 1], [40, 2]], [[40, 3]]] * 2)
        self.assertEqual(sources[0]["key"], "aircraft")
        self.assertEqual(sources[0]["flightGaps"], [[[40, 2], [40, 3]]] * 2)
        self.assertFalse(mixed_day_map(self.other, START.date())[0])
        self.assertFalse(mixed_day_map(self.owner, START.date(), flights_enabled=False)[0])
        self.assertEqual(Flight.objects.count(), 2)

    def test_read_only_archive_search(self):
        record = TimelineRecord.objects.create(owner=self.owner, kind="timelinePath", sha256="a" * 64)
        trace = []
        for i in range(3):
            TimelinePoint.objects.create(
                record=record, ordinal=i, observed_at=START + timedelta(seconds=i * 300),
                latitude=40, longitude=i,
            )
            trace.append([i * 300, 40, i, 10000, 480, 90, 0, 0, {"flight": "ABC123 "}])
        payload = {"icao": "123abc", "timestamp": START.timestamp(), "trace": trace}
        with TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "good.json").write_bytes(gzip.compress(json.dumps(payload).encode()))
            (path / "bad.json").write_bytes(b"bad")
            payload["timestamp"] += 7200
            (path / "late.json").write_text(json.dumps(payload))
            args = [directory, "--start", START.isoformat(), "--end", (START + timedelta(hours=1)).isoformat()]
            output = StringIO()
            call_command("find_adsb_flights", self.owner.username, *args, stdout=output)
            result = json.loads(output.getvalue())
            self.assertEqual(result["skipped"], 1)
            self.assertEqual(result["candidates"], [{"icao": "123abc", "matches": 3, "callsigns": ["ABC123"]}])
            with self.assertRaises(CommandError):
                call_command("find_adsb_flights", self.other.username, *args)
        self.assertFalse(Flight.objects.exists())
