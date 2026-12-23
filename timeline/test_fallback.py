from datetime import date
from hashlib import sha256
from unittest import skipUnless
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account
from tracks.gpx import analyze

from .models import TimelinePoint, TimelineRecord
from .track_fallback import latest_track_day, track_segments


DAY = date(2026, 3, 29)


def point(latitude, observed_at=None):
    time = f"<time>{observed_at}</time>" if observed_at else ""
    return f'<trkpt lat="{latitude}" lon="9">{time}</trkpt>'


@skipUnless(apps.is_installed("tracks"), "Track module is disabled")
class DayFallbackTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.owner = users.objects.create_user(username="fallback-owner")
        cls.other = users.objects.create_user(username="fallback-other")
        Account.objects.create(user=cls.owner)
        Account.objects.create(user=cls.other)

    def setUp(self):
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = self.owner.account.epoch
        session.save()
        self.url = reverse("timeline:overview")

    def track(self, identifier, *segments, owner=None):
        raw = (
            '<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk>'
            + "".join(f"<trkseg>{segment}</trkseg>" for segment in segments)
            + "</trk></gpx>"
        ).encode()
        return apps.get_model("tracks", "Track").objects.create(
            owner=owner or self.owner, original_gpx=raw, source_id=identifier,
            source_sha256=sha256(raw).hexdigest(), **analyze(raw),
        )

    def test_clips_midnight_and_dst_and_keeps_source_gaps(self):
        self.track("cross-day", "".join([
            point(41, "2026-03-28T22:59:59Z"), point(42, "2026-03-28T23:00:00Z"),
            point(43), point(44, "2026-03-29T21:59:59Z"), point(45, "2026-03-29T22:00:00Z"),
        ]), point(46, "2026-03-29T20:00:00Z"))
        self.track("foreign", point(47, "2026-03-29T12:00:00Z"), owner=self.other)
        self.assertEqual(track_segments(self.owner, DAY), ([[[42, 9]], [[44, 9]], [[46, 9]]], False))
        self.assertEqual(latest_track_day(self.owner), date(2026, 3, 30))

    def test_cross_day_fallback_respects_corrected_end(self):
        from tracks.end_markers import set_end_marker

        track = self.track("trim", "".join([
            point(41, "2026-03-28T22:59:59Z"), point(42, "2026-03-28T23:00:00Z"),
            point(43, "2026-03-29T10:00:00Z"), point(44, "2026-03-29T11:00:00Z"),
        ]))
        set_end_marker(track, 3, "Rückfahrt")
        self.assertEqual(track_segments(self.owner, DAY), ([[[42, 9], [43, 9]]], False))

    def test_default_ignores_invalid_coordinates_and_other_accounts(self):
        self.track("ours", point(41, "2026-03-29T08:00:00Z") + point(120, "2026-04-04T08:00:00Z"))
        self.track("theirs", point(43, "2026-04-09T08:00:00Z"), owner=self.other)
        response = self.client.get(self.url)
        self.assertEqual(response.context["day"], DAY)
        self.assertEqual(response.context["map_segments"], [[[41, 9]]])
        self.assertContains(response, "timeline-source-tracks")

    def test_google_geometry_supersedes_both_fallbacks_but_technical_data_does_not(self):
        self.track("ours", point(41, "2026-03-29T08:00:00Z"))
        TimelineRecord.objects.create(owner=self.owner, kind="wifiScan", local_start=DAY, sha256="w" * 64)
        with patch("timeline.views.apps") as registry, patch(
            "timeline.views.health_segments", return_value=([[[42, 8]]], False),
        ) as health:
            registry.is_installed.return_value = True
            fallback = self.client.get(self.url, {"tag": DAY.isoformat()})
            self.assertEqual(fallback.context["map_segments"], [[[41, 9]], [[42, 8]]])
            self.assertContains(fallback, "timeline-source-tracks")
            self.assertContains(fallback, "timeline-source-health")
            health.assert_called_once_with(self.owner, DAY)

            record = TimelineRecord.objects.create(
                owner=self.owner, kind="visit", local_start=DAY, local_end=DAY, sha256="g" * 64,
            )
            TimelinePoint.objects.create(record=record, ordinal=0, latitude=40, longitude=7)
            health.reset_mock()
            with patch("timeline.views.track_segments") as tracks:
                google = self.client.get(self.url, {"tag": DAY.isoformat()})
            self.assertEqual(google.context["map_segments"], [[[40, 7]]])
            self.assertContains(google, "Quelle: Google-Zeitachse")
            self.assertNotContains(google, "timeline-map-sources")
            tracks.assert_not_called()
            health.assert_not_called()

    def test_default_selects_the_latest_drawable_day_across_sources(self):
        self.track("ours", point(41, "2026-03-29T08:00:00Z"))
        old = date(2026, 3, 28)
        record = TimelineRecord.objects.create(owner=self.owner, kind="visit", local_start=old, sha256="g" * 64)
        TimelinePoint.objects.create(record=record, ordinal=0, latitude=40, longitude=7)
        health_day = date(2026, 3, 30)
        with patch("timeline.views.apps") as registry, patch(
            "timeline.views.latest_health_day", return_value=health_day,
        ), patch("timeline.views.health_segments", return_value=([[[42, 8]]], False)) as health:
            registry.is_installed.return_value = True
            response = self.client.get(self.url)
        self.assertEqual(response.context["day"], health_day)
        self.assertEqual(response.context["map_segments"], [[[42, 8]]])
        health.assert_called_once_with(self.owner, health_day)

    def test_source_geometry_is_sampled_with_an_explicit_limit(self):
        self.track("many", "".join(point(latitude, "2026-03-29T08:00:00Z") for latitude in range(41, 49)))
        with patch("timeline.track_fallback.POINT_LIMIT", 3):
            self.assertEqual(track_segments(self.owner, DAY), ([[[41, 9], [44, 9], [48, 9]]], True))


class OptionalTrackModuleTests(TestCase):
    def test_missing_tracks_need_no_queries(self):
        with patch("timeline.track_fallback.apps") as registry, self.assertNumQueries(0):
            registry.is_installed.return_value = False
            self.assertEqual(track_segments(None, DAY), ([], False))
            self.assertIsNone(latest_track_day(None))
            registry.get_model.assert_not_called()
