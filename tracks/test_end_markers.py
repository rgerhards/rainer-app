from hashlib import sha256
from unittest import SkipTest

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase

if not apps.is_installed("tracks"):
    raise SkipTest("Tracks sind in diesem Lauf deaktiviert.")

from .end_markers import apply_end_marker, set_end_marker
from .gpx import analyze, editable_segments
from .models import Track, TrackEndMarker
from .route_sample_v1 import route_geometry
from .test_tracks import GPS


class TrackEndMarkerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.original = analyze(GPS)
        original_fields = {**cls.original, "title": "Bearbeiteter Titel"}
        cls.track = Track.objects.create(
            owner=get_user_model().objects.create_user("end-marker-owner"),
            source_id="1", source_sha256=sha256(GPS).hexdigest(), original_gpx=GPS,
            route_sample=route_geometry(cls.original["segments"], cls.original["quality_issues"]),
            **original_fields,
        )

    def test_persists_clipped_analysis_and_restores_original(self):
        set_end_marker(self.track, 4, "Manuell gewählt.")
        self.track.refresh_from_db()
        self.assertEqual(self.track.title, "Bearbeiteter Titel")
        self.assertEqual(self.track.end_marker.end_index, 4)
        self.assertEqual(self.track.end_marker.source_sha256, sha256(GPS).hexdigest())
        self.assertEqual(bytes(self.track.original_gpx), GPS)
        self.assertEqual(self.track.point_count, 4)
        self.assertEqual(self.track.valid_point_count, 3)
        self.assertEqual([len(segment) for segment in self.track.segments], [2, 1])
        self.assertEqual(self.track.duration_s, 1860)
        self.assertEqual(self.track.ascent_m, 400)
        self.assertIsNone(self.track.max_speed_kmh)
        self.assertNotIn("high_speed", self.track.quality_issues)
        self.assertNotIn("segment_break", self.track.quality_issues)
        self.assertNotEqual(self.track.geometry_sha256, self.original["geometry_sha256"])
        self.assertEqual(self.track.route_sample, route_geometry(self.track.segments, self.track.quality_issues))
        self.assertTrue(apply_end_marker(self.track))
        self.assertEqual(self.track.original_distance_m, self.original["distance_m"])
        self.assertEqual(self.track.original_ended_at, self.original["ended_at"])
        self.assertEqual(self.track.original_point_count, self.original["point_count"])

        set_end_marker(self.track, None, "Originalende wiederhergestellt.")
        self.track.refresh_from_db()
        self.assertIsNone(self.track.end_marker.end_index)
        self.assertFalse(apply_end_marker(self.track))
        for field, value in self.original.items():
            if field != "title":
                self.assertEqual(getattr(self.track, field), value, field)
        self.assertEqual(bytes(self.track.original_gpx), GPS)
        self.assertEqual(self.track.title, "Bearbeiteter Titel")

    def test_automatic_work_preserves_manual_end_and_reset(self):
        automatic = set_end_marker(self.track, 2, "Automatische Erkennung.", automatic=True)
        self.assertTrue(automatic.automatic)
        self.track.refresh_from_db()
        self.assertTrue(self.track.route_sample)
        for index in (4, None):
            with self.subTest(index=index):
                set_end_marker(self.track, index, "Meine Auswahl.")
                self.assertIsNone(set_end_marker(self.track, 2, "Neuer Vorschlag.", automatic=True))
                self.track.refresh_from_db()
                self.assertEqual(self.track.end_marker.end_index, index)
                self.assertFalse(self.track.end_marker.automatic)
                self.assertEqual(self.track.end_marker.reason, "Meine Auswahl.")

    def test_invalid_or_stale_point_decisions_leave_original_unchanged(self):
        for index in (1, 3, 6, 8, True):
            with self.subTest(index=index), self.assertRaises(ValueError):
                set_end_marker(self.track, index, "Ungültige Auswahl.")
        stale = Track.objects.get(pk=self.track.pk)
        stale.source_sha256 = "a" * 64
        with self.assertRaisesMessage(ValueError, "zwischenzeitlich geändert"):
            set_end_marker(stale, 2, "Veraltete Auswahl.")
        self.assertFalse(TrackEndMarker.objects.exists())
        self.track.refresh_from_db()
        self.assertEqual(self.track.distance_m, self.original["distance_m"])

    def test_refuses_source_bytes_that_no_longer_match_the_import(self):
        Track.objects.filter(pk=self.track.pk).update(original_gpx=GPS + b"\n")
        with self.assertRaisesMessage(ValueError, "Prüfsumme"):
            set_end_marker(self.track, 2, "Fremde Quelldatei.")
        self.assertFalse(TrackEndMarker.objects.exists())

    def test_editor_points_retain_raw_indices_and_boundaries(self):
        segments = editable_segments(GPS)
        self.assertEqual([[point["index"] for point in segment] for segment in segments], [[1, 2], [4, 5], [6]])
        self.assertIsNone(segments[-1][0]["time"])
        self.assertEqual(segments[0][0]["time"].isoformat(), "2026-01-01T10:00:00+00:00")
