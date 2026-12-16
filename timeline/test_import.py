from copy import deepcopy
from datetime import date
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account

from .import_google import import_google_timeline
from .models import TimelineOccurrence, TimelinePoint, TimelineRecord, TimelineSource
from .queries import locations_for_period
from .test_inspect_google import COORDINATE, END, START, export_bytes


DAY = date(2026, 3, 15)
POS = {"position": {"LatLng": COORDINATE, "timestamp": START}}
VISIT = {
    "startTime": START, "endTime": END,
    "visit": {"topCandidate": {
        "placeId": "SYNTHETIC", "semanticType": "HOME", "placeLocation": {"latLng": COORDINATE},
    }},
}
PATH = {
    "startTime": START, "endTime": END,
    "timelinePath": [{"point": COORDINATE, "time": START}, {"point": "-10°, 12.26°", "time": END}],
}


class TimelineImportTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.owner = users.objects.create_user(username="owner")
        cls.other = users.objects.create_user(username="other")
        Account.objects.create(user=cls.owner)
        Account.objects.create(user=cls.other)

    def load(self, document, owner=None, *, write=True):
        data = export_bytes(document)
        account = owner or self.owner
        receipt = import_google_timeline(
            account, BytesIO(data), expected_sha256=sha256(data).hexdigest() if write else None,
        )
        return data, receipt

    def log_in(self, user):
        self.client.force_login(user)
        session = self.client.session
        session["account_epoch"] = user.account.epoch
        session.save()

    def test_preview_source_archive_duplicates_and_versions(self):
        original = {"semanticSegments": [VISIT, PATH], "rawSignals": [POS, POS], "userLocationProfile": {}}
        data, receipt = self.load(original, write=False)
        self.assertEqual(receipt["records"], {"new": 4, "already_present": 0, "repeated_in_source": 1})
        self.assertEqual(TimelineSource.objects.count(), 0)
        self.assertEqual(TimelineRecord.objects.count(), 0)
        with self.assertRaisesMessage(ValueError, "Prüfsumme"):
            import_google_timeline(self.owner, BytesIO(data), expected_sha256="0" * 64)
        self.assertEqual(TimelineSource.objects.count(), 0)

        self.load(original)
        self.assertEqual(bytes(TimelineSource.objects.get().original), data)
        self.assertEqual(TimelineOccurrence.objects.count(), 5)
        self.assertEqual(TimelinePoint.objects.count(), 4)
        self.assertEqual(
            list(TimelineOccurrence.objects.filter(record__kind="position").values_list("ordinal", flat=True)),
            [0, 1],
        )
        _, repeat = self.load(original)
        self.assertTrue(repeat["source_already_imported"])
        self.assertEqual(TimelineOccurrence.objects.count(), 5)

        correction = deepcopy(VISIT)
        correction["visit"]["topCandidate"]["semanticType"] = "WORK"
        _, delta = self.load({"semanticSegments": [correction, PATH]})
        self.assertEqual(delta["records"], {"new": 1, "already_present": 1, "repeated_in_source": 0})
        self.assertEqual(TimelineRecord.objects.filter(kind="visit").count(), 2)
        self.assertEqual(TimelineRecord.objects.filter(kind="position").count(), 1)
        self.assertEqual(TimelineRecord.objects.get(kind="timelinePath").occurrences.count(), 2)

    def test_command_preview_and_confirm(self):
        raw = export_bytes({"semanticSegments": [VISIT]})
        with TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic.json"
            path.write_bytes(raw)
            output = StringIO()
            call_command("import_google_timeline", self.owner.username, str(path), stdout=output)
            self.assertIn(sha256(raw).hexdigest(), output.getvalue())
            self.assertEqual(TimelineSource.objects.count(), 0)
            call_command("import_google_timeline", self.owner.username, str(path),
                         "--apply", sha256(raw).hexdigest(), stdout=StringIO())
            self.assertEqual(TimelineSource.objects.count(), 1)

    def test_owner_scoped_date_and_coordinate_search_and_download(self):
        data, _ = self.load({"semanticSegments": [VISIT, PATH], "rawSignals": [POS]})
        self.load({"semanticSegments": [VISIT]}, self.other)
        other_visit = TimelineRecord.objects.get(owner=self.other)
        other_source = TimelineSource.objects.get(owner=self.other)
        own_source = TimelineSource.objects.get(owner=self.owner)
        overview = reverse("timeline:overview")
        self.assertEqual(self.client.get(overview).status_code, 302)
        self.log_in(self.owner)
        response = self.client.post(overview, {
            "from_day": DAY.isoformat(), "to_day": DAY.isoformat(),
            "kind": "visit", "place": "synthetic",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page"].paginator.count, 1)
        self.assertNotContains(response, reverse("timeline:detail", args=[other_visit.pk]))
        coordinates = self.client.post(overview, {"latitude": "-10.05", "longitude": "12.25", "kind": "all"})
        self.assertEqual(coordinates.context["page"].paginator.count, 3)
        wrong_day = self.client.post(overview, {"to_day": "2026-03-14"})
        self.assertEqual(wrong_day.context["page"].paginator.count, 0)
        self.assertEqual(self.client.get(reverse("timeline:detail", args=[other_visit.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("timeline:original", args=[other_source.pk])).status_code, 404)
        response = self.client.get(reverse("timeline:original", args=[own_source.pk]))
        self.assertEqual(response.content, data)
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_paginates_and_provides_complete_points_for_owner_and_period(self):
        variants = [VISIT | {"testSourceIndex": index} for index in range(26)]
        self.load({"semanticSegments": [*variants, PATH]})
        self.load({"semanticSegments": [PATH]}, self.other)
        self.log_in(self.owner)
        response = self.client.post(reverse("timeline:overview"), {"kind": "visit", "seite": "2"})
        self.assertEqual(response.context["page"].number, 2)
        self.assertEqual(len(response.context["page"].object_list), 1)
        self.assertEqual(locations_for_period(self.owner, DAY, DAY).count(), 27)
        path = locations_for_period(self.owner, DAY, DAY).get(kind="timelinePath")
        self.assertEqual([point.ordinal for point in path.points.all()], [0, 1])
        self.assertEqual(path.owner_id, self.owner.pk)
        self.assertFalse(locations_for_period(self.owner, date(2026, 3, 14), date(2026, 3, 14)).exists())

    def test_calendar_search_uses_local_offsets_from_export(self):
        segment = VISIT | {"startTimeTimezoneUtcOffsetMinutes": 0, "endTimeTimezoneUtcOffsetMinutes": 0}
        self.load({"semanticSegments": [segment]})
        local_day = date(2026, 3, 14)
        self.assertEqual(locations_for_period(self.owner, local_day, local_day).get().local_start, local_day)
        self.assertFalse(locations_for_period(self.owner, DAY, DAY).exists())

    def test_map_data_and_tile_permission_are_limited_to_map_pages(self):
        memory = {"startTime": START, "endTime": END, "timelineMemory": {}}
        self.load({"semanticSegments": [PATH, memory]})
        self.log_in(self.owner)
        path = TimelineRecord.objects.get(kind="timelinePath")
        detail = self.client.get(reverse("timeline:detail", args=[path.pk]))
        self.assertEqual(detail.context["map_segments"], [[[-10.05, 12.25], [-10.0, 12.26]]])
        self.assertContains(detail, 'id="timeline-map-points"')
        self.assertContains(detail, 'id="timeline-map-tiles" data-map-background')
        self.assertContains(detail, "Standardmäßig ist die OpenStreetMap-Karte eingeschaltet")
        self.assertContains(detail, "2026-03-14 22:10:00")
        self.assertIn("https://tile.openstreetmap.org", detail.headers["Content-Security-Policy"])
        self.assertNotContains(detail, "https://tile.openstreetmap.org")
        memory = TimelineRecord.objects.get(kind="timelineMemory")
        detail_without_points = self.client.get(reverse("timeline:detail", args=[memory.pk]))
        self.assertNotContains(detail_without_points, 'id="timeline-map"')
        overview = self.client.get(reverse("timeline:overview"))
        self.assertIn("https://tile.openstreetmap.org", overview.headers["Content-Security-Policy"])
        records = self.client.get(reverse("timeline:records"))
        self.assertNotIn("https://tile.openstreetmap.org", records.headers["Content-Security-Policy"])
        self.assertNotIn("https://tiles.maps.eox.at", records.headers["Content-Security-Policy"])
        self.assertNotIn("arcgis", records.headers["Content-Security-Policy"])

    def test_day_map_filters_source_local_days_and_uses_raw_points_without_a_path(self):
        start = "2026-03-14T20:50:00Z"
        end = "2026-03-15T00:10:00Z"
        path = {
            "startTime": start, "endTime": end,
            "startTimeTimezoneUtcOffsetMinutes": 120, "endTimeTimezoneUtcOffsetMinutes": 120,
            "timelinePath": [
                {"point": "1°, 11°", "time": start},
                {"point": "2°, 12°", "time": "2026-03-14T22:00:00Z"},
                {"point": "3°, 13°", "time": end},
            ],
        }
        visit = VISIT | {"startTime": "2026-03-15T23:40:00+02:00", "endTime": "2026-03-16T00:00:00+02:00"}
        later = {"position": {"LatLng": "9°, 19°", "timestamp": "2026-03-16T08:00:00+02:00"}}
        self.load({"semanticSegments": [path, visit], "rawSignals": [POS, later]})
        private_point = {"position": {"LatLng": "41°, 21°", "timestamp": "2026-03-17T08:00:00+02:00"}}
        self.load({"semanticSegments": [], "rawSignals": [private_point]}, self.other)
        self.log_in(self.owner)
        overview = reverse("timeline:overview")
        previous = self.client.get(overview, {"tag": "2026-03-14"})
        self.assertEqual(previous.context["map_segments"], [[[1.0, 11.0]]])
        day = self.client.get(overview, {"tag": "2026-03-15"})
        self.assertEqual(day.context["map_segments"], [[[2.0, 12.0], [3.0, 13.0]], [[-10.05, 12.25]]])
        self.assertContains(day, '?tag=2026-03-14" rel="prev"')
        self.assertContains(day, '?tag=2026-03-16" rel="next"')
        self.assertContains(day, 'id="timeline-map-tiles" data-map-background')
        self.assertContains(day, reverse("timeline:records"))
        self.assertIn("no-store", day.headers["Cache-Control"])
        default = self.client.get(overview)
        self.assertEqual(default.context["day"], date(2026, 3, 16))
        self.assertEqual(default.context["map_segments"], [[[9.0, 19.0]]])
        only_other = self.client.get(overview, {"tag": "2026-03-17"})
        self.assertEqual(only_other.context["map_segments"], [])
        self.assertNotContains(only_other, 'id="timeline-map-points"')

    def test_default_uses_latest_actual_point_day_and_month_navigation(self):
        path = PATH | {"endTime": "2026-03-20T00:00:00+02:00"}
        self.load({"semanticSegments": [path]})
        self.log_in(self.owner)
        overview = reverse("timeline:overview")
        response = self.client.get(overview)
        self.assertEqual(response.context["day"], DAY)
        self.assertTrue(response.context["map_segments"])
        month = self.client.get(overview, {"monat": 2, "jahr": 2024})
        self.assertEqual(month.context["day"], date(2024, 2, 1))
        leap_day = self.client.get(overview, {"tag": "2024-02-29"})
        self.assertEqual(leap_day.context["next_day"], date(2024, 3, 1))
        invalid = self.client.get(overview, {"tag": "2025-02-29"})
        self.assertTrue(invalid.context["day_form"].errors)

    def test_day_map_handles_offset_changes_with_utc_and_local_point_times(self):
        path = {
            "startTime": "2026-03-14T20:00:00Z", "endTime": "2026-03-15T03:00:00Z",
            "startTimeTimezoneUtcOffsetMinutes": 120, "endTimeTimezoneUtcOffsetMinutes": -120,
            "timelinePath": [
                {"point": "1°, 11°", "time": "2026-03-15T00:00:00+03:00"},
                {"point": "2°, 12°", "time": "2026-03-14T22:30:00Z"},
                {"point": "3°, 13°", "time": "2026-03-15T00:30:00Z"},
            ],
        }
        self.load({"semanticSegments": [path]})
        self.log_in(self.owner)
        overview = reverse("timeline:overview")
        first = self.client.get(overview, {"tag": "2026-03-14"})
        second = self.client.get(overview, {"tag": "2026-03-15"})
        self.assertEqual(first.context["map_segments"], [[[3.0, 13.0]]])
        self.assertEqual(second.context["map_segments"], [[[1.0, 11.0], [2.0, 12.0]]])

    def test_large_path_map_follows_point_page_without_losing_points(self):
        path = PATH | {"timelinePath": [
            {"point": f"-10°, {12 + index / 100}°", "time": START} for index in range(52)
        ]}
        self.load({"semanticSegments": [path]})
        self.log_in(self.owner)
        record = TimelineRecord.objects.get()
        with patch("timeline.views.MAP_POINT_LIMIT", 50):
            detail = self.client.get(reverse("timeline:detail", args=[record.pk]), {"punkte": 2})
        self.assertContains(detail, "Die Karte zeigt die Punkte der aktuellen Tabellenseite.")
        self.assertEqual(detail.context["map_segments"], [[[-10.0, 12.5], [-10.0, 12.51]]])
        self.assertEqual(detail.context["points"].paginator.count, 52)

    def test_map_splits_path_at_missing_points_and_unreliable_timestamps(self):
        path = PATH | {"timelinePath": [
            {"point": "-10°, 12°", "time": START},
            {"point": "-10°, 13°", "time": END},
            {"point": "invalid", "time": END},
            {"point": "-10°, 15°", "time": END},
            {"point": "-10°, 16°", "time": START},
            {"point": "-10°, 17°"},
            {"point": "-10°, 18°", "time": START},
            {"point": "-10°, 19°", "time": END},
        ]}
        self.load({"semanticSegments": [path]})
        self.log_in(self.owner)
        record = TimelineRecord.objects.get()
        detail = self.client.get(reverse("timeline:detail", args=[record.pk]))
        self.assertEqual(detail.context["map_segments"], [
            [[-10.0, 12.0], [-10.0, 13.0]], [[-10.0, 15.0]], [[-10.0, 16.0]], [[-10.0, 17.0]],
            [[-10.0, 18.0], [-10.0, 19.0]],
        ])
        self.assertEqual(detail.context["points"].paginator.count, 7)
