from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from unittest import SkipTest
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from accounts.models import Account

if not apps.is_installed("tracks"):
    raise SkipTest("Tracks sind in diesem Lauf deaktiviert.")

from .gpx import analyze
from .models import Track, TrackVacationAssignment


GPS = b"""<?xml version="1.0" encoding="UTF-8"?>
<gpx xmlns="http://www.topografix.com/GPX/1/1">
  <trk><name>Teststrecke &lt;script&gt;</name><trkseg>
    <trkpt lat="47" lon="11"><time>2026-01-01T10:00:00Z</time><ele>100</ele></trkpt>
    <trkpt lat="47.01" lon="11"><time>2026-01-01T09:59:00Z</time><ele>500</ele></trkpt>
    <trkpt lat="NaN" lon="11"/>
    <trkpt lat="48" lon="11"><time>2026-01-01T10:30:00Z</time><ele>100</ele></trkpt>
    <trkpt lat="49" lon="11"><time>2026-01-01T10:30:01Z</time><ele>101</ele></trkpt>
  </trkseg><trkseg><trkpt lat="50" lon="11"><time>2026-01-01T11:00:00</time></trkpt></trkseg></trk>
</gpx>
"""
EMPTY = b"<gpx><trk><name>Punktloser Track</name></trk></gpx>"


def _export(*files):
    rows = [
        {"id": source_id, "sha256": sha256(raw).hexdigest(), "trackpoints": count, "bytes": len(raw)}
        for source_id, raw, count in files
    ]
    return {
        "manifest.json": json.dumps({"count": len(rows), "tracks": rows}).encode(),
        **{f"{source_id}.gpx": raw for source_id, raw, _ in files},
    }


class AnalysisTests(SimpleTestCase):
    def test_long_interval_with_nearby_positions_is_a_pause(self):
        track = analyze(b"""
            <gpx><trk><trkseg>
                <trkpt lat="47" lon="11"><time>2026-01-01T10:00:00Z</time><ele>100</ele></trkpt>
                <trkpt lat="47.0000234" lon="11"><time>2026-01-01T10:17:24Z</time><ele>100</ele></trkpt>
            </trkseg></trk></gpx>
        """)
        self.assertEqual(track["quality_issues"], {})
        self.assertEqual(track["duration_s"], 1044)
        self.assertEqual(track["distance_m"], 3)

    def test_only_long_intervals_outside_the_pause_rules_count_as_gaps(self):
        track = analyze(b"""
            <gpx><trk><trkseg>
                <trkpt lat="47" lon="11"><time>2026-01-01T10:00:00Z</time><ele>100</ele></trkpt>
                <trkpt lat="47.0000234" lon="11"><time>2026-01-01T10:17:24Z</time><ele>100</ele></trkpt>
                <trkpt lat="47.0003" lon="11"><time>2026-01-01T10:33:00Z</time><ele>100</ele></trkpt>
                <trkpt lat="NaN" lon="11"><time>2026-01-01T10:49:00Z</time><ele>100</ele></trkpt>
                <trkpt lat="47.0003" lon="11"><time>2026-01-01T11:05:00Z</time><ele>100</ele></trkpt>
                <trkpt lat="47.0006" lon="11"><time>2026-01-01T11:20:00Z</time><ele>100</ele></trkpt>
            </trkseg></trk></gpx>
        """)
        self.assertEqual(track["quality_issues"], {
            "time_gap": {"count": 3, "points": [3, 4, 5]},
            "invalid_position": {"count": 1, "points": [4]},
        })

    def test_quality_keeps_jumps_and_marks_invalid_points(self):
        track = analyze(GPS)
        self.assertEqual(track["point_count"], 6)
        self.assertEqual(track["valid_point_count"], 5)
        self.assertEqual([len(segment) for segment in track["segments"]], [2, 2, 1])
        self.assertEqual(track["ascent_m"], 401)
        self.assertEqual(track["duration_s"], 1861)
        self.assertEqual(track["quality_issues"]["time_reversal"]["points"], [2])
        self.assertEqual(track["quality_issues"]["invalid_position"]["points"], [3])
        self.assertEqual(track["quality_issues"]["high_speed"]["points"], [5])
        self.assertEqual(track["quality_issues"]["invalid_time"]["points"], [6])

    def test_retains_pointless_track_and_rejects_doctype(self):
        self.assertIn("few_points", analyze(EMPTY)["quality_issues"])
        self.assertEqual(analyze(EMPTY)["segments"], [])
        with self.assertRaises(ValueError):
            analyze(b"<!DOCTYPE gpx><gpx/>")


class ImportAndAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = Account.objects.create(user=users.create_user("track-owner"))
        cls.other = Account.objects.create(user=users.create_user("track-other"))

    def test_existing_pause_keeps_other_warnings_and_original(self):
        from importlib import import_module
        from django.db import connection

        raw = (b'<gpx><trk><trkseg>'
               b'<trkpt lat="47" lon="11"><time>2026-01-01T10:00:00Z</time></trkpt>'
               b'<trkpt lat="47" lon="11"><time>2026-01-01T10:20:00Z</time></trkpt>'
               b'</trkseg></trk></gpx>')
        data = analyze(raw)
        data["analysis_version"] = 1
        data["quality_issues"]["time_gap"] = {"count": 1, "points": [2]}
        track = Track.objects.create(owner=self.owner.user, source_id="123", original_gpx=raw,
                                     source_sha256=sha256(raw).hexdigest(), **data)
        migration = import_module("tracks.migrations.0004_recheck_time_gaps")
        migration.refresh_gaps(apps, connection.schema_editor())
        track.refresh_from_db()
        self.assertEqual(track.quality_issues, analyze(raw)["quality_issues"])
        self.assertEqual(track.analysis_version, 2)
        self.assertEqual(bytes(track.original_gpx), raw)

    def login(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def test_preview_tar_retry_and_account_boundary(self):
        tar_bytes = BytesIO()
        with tarfile.open(fileobj=tar_bytes, mode="w") as archive:
            for name, raw in _export((1, GPS, 6), (2, EMPTY, 0)).items():
                member = tarfile.TarInfo(f"./{name}")
                member.size = len(raw)
                archive.addfile(member, BytesIO(raw))

        def run(*options):
            with patch("sys.stdin") as stdin:
                stdin.buffer = BytesIO(tar_bytes.getvalue())
                call_command(
                    "import_outdooractive_tracks", self.owner.user.username, "-", *options, stdout=StringIO(),
                )

        run()
        self.assertFalse(Track.objects.exists())
        run("--apply")
        track = Track.objects.get(source_id="1")
        TrackVacationAssignment.objects.create(track=track)
        run("--apply")
        self.assertEqual(Track.objects.count(), 2)
        self.assertEqual(TrackVacationAssignment.objects.count(), 1)

        overview = reverse("tracks:overview")
        detail = reverse("tracks:detail", args=[track.pk])
        original = reverse("tracks:original", args=[track.pk])
        self.assertEqual(self.client.get(detail).status_code, 302)
        self.login(self.other)
        self.assertNotContains(self.client.get(overview), "Teststrecke")
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.client.get(original).status_code, 404)

        self.login(self.owner)
        response = self.client.get(detail)
        self.assertContains(response, "Teststrecke &lt;script&gt;")
        self.assertContains(response, 'id="track-geometry"')
        self.assertContains(response, 'id="track-map-tiles" data-map-background')
        self.assertContains(response, "Standardmäßig ist die OpenStreetMap-Karte eingeschaltet")
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertIn("https://tile.openstreetmap.org", response.headers["Content-Security-Policy"])
        self.assertIn("https://tiles.maps.eox.at", response.headers["Content-Security-Policy"])
        self.assertIn("connect-src 'self' https://ibasemaps-api.arcgis.com", response.headers["Content-Security-Policy"])
        self.assertContains(response, 'name="track-map-background" value="aerial"')
        self.assertContains(response, 'name="track-map-background-opacity" min="10" max="100"')
        self.assertEqual(response.headers["Referrer-Policy"], "strict-origin-when-cross-origin")
        self.assertNotIn("https://tile.openstreetmap.org", self.client.get(overview).headers["Content-Security-Policy"])
        download = self.client.get(original)
        self.assertIn("attachment", download.headers["Content-Disposition"])
        self.assertEqual(b"".join(download.streaming_content), GPS)

    def test_late_checksum_mismatch_rolls_back_whole_import(self):
        files = _export((1, GPS, 6), (2, EMPTY, 0))
        files["2.gpx"] = EMPTY.replace(b"Punktloser", b"Anderer   ")
        with TemporaryDirectory() as directory:
            for name, raw in files.items():
                (Path(directory) / name).write_bytes(raw)
            with self.assertRaisesMessage(CommandError, "SHA-256"):
                call_command("import_outdooractive_tracks", self.owner.user.username, directory, "--apply")
        self.assertFalse(Track.objects.exists())

    def test_owner_can_set_extend_and_reset_track_end(self):
        track = Track.objects.create(
            owner=self.owner.user, source_id="1", source_sha256=sha256(GPS).hexdigest(),
            original_gpx=GPS, moving_time_s=1200, **analyze(GPS),
        )
        detail = reverse("tracks:detail", args=[track.pk])
        self.login(self.other)
        self.assertEqual(self.client.post(detail, {"decision": "map", "end_index": "2"}).status_code, 404)

        self.login(self.owner)
        self.assertRedirects(self.client.post(detail, {"decision": "map", "end_index": "2"}), detail)
        corrected = self.client.get(detail)
        self.assertContains(corrected, "Manuell gekürzt")
        self.assertContains(corrected, "Nach Korrektur")
        self.assertContains(corrected, "Zeit in Bewegung (Originalstrecke)")
        self.assertContains(corrected, "0 h 20 min")
        self.assertEqual(corrected.context["track"].point_count, 2)
        self.assertEqual(corrected.context["editor_data"]["endIndex"], 2)
        self.assertEqual(corrected.context["editor_data"]["segments"][-1][-1][2], 6)

        invalid = self.client.post(detail, {"decision": "map", "end_index": "3"})
        self.assertContains(invalid, "Wähle einen früheren Endpunkt")
        track.refresh_from_db()
        self.assertEqual(track.point_count, 2)

        self.assertRedirects(
            self.client.post(detail, {"decision": "time", "end_time": "2026-01-01T11:30:00"}), detail,
        )
        track.refresh_from_db()
        self.assertEqual(track.point_count, 4)
        self.assertEqual(track.end_marker.end_index, 4)
        self.assertEqual(b"".join(self.client.get(reverse("tracks:original", args=[track.pk])).streaming_content), GPS)

        self.assertRedirects(self.client.post(detail, {"decision": "reset"}), detail)
        track.refresh_from_db()
        self.assertEqual(track.point_count, 6)
        self.assertIsNone(track.end_marker.end_index)
        self.assertEqual(track.moving_time_s, 1200)
        self.assertContains(self.client.get(detail), "<dt>Zeit in Bewegung</dt>")
        self.assertNotContains(self.client.get(detail), "Manuell gekürzt")

    def test_detail_shows_moving_time_only_when_available(self):
        track = Track.objects.create(
            owner=self.owner.user, source_id="1", original_gpx=GPS,
            source_sha256=sha256(GPS).hexdigest(), **analyze(GPS),
        )
        self.login(self.owner)
        detail = reverse("tracks:detail", args=[track.pk])
        self.assertNotContains(self.client.get(detail), "Zeit in Bewegung")

        for seconds, label in ((624, "0 h 10 min"), (0, "0 h 0 min")):
            with self.subTest(seconds=seconds):
                track.moving_time_s = seconds
                track.save(update_fields=["moving_time_s"])
                self.assertContains(
                    self.client.get(detail), f"<dt>Zeit in Bewegung</dt><dd>{label}</dd>", html=True,
                )

    def test_import_moving_time_requires_matching_gpx_and_owner(self):
        digest = sha256(GPS).hexdigest()
        track = Track.objects.create(owner=self.owner.user, source_id="12", original_gpx=GPS,
                                     source_sha256=digest, **analyze(GPS))

        def store(user=self.owner.user, checksum=digest, seconds=100, apply=True):
            call_command("set_outdooractive_time", user.username, "12", checksum, str(seconds),
                         apply=apply, stdout=StringIO())

        store(apply=False)
        track.refresh_from_db()
        self.assertIsNone(track.moving_time_s)
        for kw in [{"user": self.other.user}, {"checksum": "0"*64}, {"seconds": -1}, {"seconds": 9000}]:
            with self.assertRaises(CommandError):
                store(**kw)
        from .end_markers import set_end_marker

        set_end_marker(track, 2, "Test")
        self.assertLess(track.duration_s, 100)
        store()
        store()
        with self.assertRaises(CommandError):
            store(seconds=200)
        track.refresh_from_db()
        self.assertEqual(track.moving_time_s, 100)
