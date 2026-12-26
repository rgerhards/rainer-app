from datetime import UTC, datetime, timedelta
from importlib import import_module
from types import SimpleNamespace
from unittest import SkipTest
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.models import Account

if not apps.is_installed("tracks"):
    raise SkipTest("Tracks sind in diesem Lauf deaktiviert.")

from .groups import route_groups
from .models import Track, TrackVacationAssignment
from .route_geometry import similar_route
from .route_sample_v1 import route_geometry


class RouteSampleTests(SimpleTestCase):
    def test_short_multisegment_route_excludes_unrecorded_gap(self):
        sample = route_geometry([[[48, 11], [48, 11.00045]], [[48, 11.00065], [48, 11.0011]]], {})
        self.assertTrue(sample)
        self.assertTrue(all(not 11.00045 < longitude < 11.00065 for _, longitude in sample))
        self.assertEqual(route_geometry([[[48, 11], [48, 11.00045]], [[48, 11.01], [48, 11.0105]]], {}), [])

        short = route_geometry([[[48, 11], [48, 11.0005]]], {})
        nearby = route_geometry([[[48.00002, 11], [48.00002, 11.0005]]], {})
        parallel = route_geometry([[[48.0001, 11], [48.0001, 11.0005]]], {})
        self.assertTrue(similar_route(short, nearby, 37, 37))
        self.assertFalse(similar_route(short, parallel, 37, 37))

    def test_candidate_index_connects_nearby_routes_across_longitude_seam(self):
        def track(longitude, backwards=False):
            points = [[0, longitude], [.005, longitude]]
            if backwards:
                points.reverse()
            return SimpleNamespace(
                route_sample=route_geometry([points], {}), geometry_sha256="",
                valid_point_count=2, distance_m=556,
            )

        newest, older = track(179.99995), track(-179.99995, backwards=True)
        self.assertEqual(route_groups([newest, older]), [[newest, older]])


class RouteGroupTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = Account.objects.create(user=users.create_user("route-owner"))
        cls.other = Account.objects.create(user=users.create_user("other-route-owner"))

    def setUp(self):
        self.client.force_login(self.owner.user)
        session = self.client.session
        session["account_epoch"] = self.owner.epoch
        session.save()

    def track(self, source_id, title, *, day=0, shift=0, bend=0, backwards=False, owner=None):
        points = [
            [48.0 + (bend if index in (2, 3) else 0), 11 + shift + index / 300]
            for index in range(6)
        ]
        if backwards:
            points.reverse()
        return Track.objects.create(
            owner=owner or self.owner.user,
            source_id=str(source_id),
            source_sha256="a" * 64,
            original_gpx=b"<gpx/>",
            title=title,
            started_at=datetime(2026, 8, 1, 10, tzinfo=UTC) + timedelta(days=day),
            point_count=6,
            valid_point_count=6,
            segments=[points],
            route_sample=route_geometry([points], {}),
            distance_m=1250,
            quality_issues={},
            analysis_version=1,
        )

    def test_preview_and_trip_links_respect_ownership(self):
        if not apps.is_installed("vacations"):
            self.skipTest("Reisen deaktiviert")
        from vacations.models import Vacation, VacationSource

        for owner in (self.owner, self.other):
            source = VacationSource.objects.create(owner=owner.user, checksum=str(owner.pk))
            trip = Vacation.objects.create(source=source, first_line=1, last_line=1, destination=owner.user.username)
            TrackVacationAssignment.objects.create(track=self.track(owner.pk, "Runde"), vacation=trip)
        response = self.client.get(reverse("tracks:overview"))
        self.assertContains(response, 'class="track-preview"', count=2)
        self.assertContains(response, '>route-owner</a>')
        self.assertNotContains(response, "other-route-owner")

    def test_group_spans_pages_and_keeps_each_recording_newest_first(self):
        old = self.track(1, "Alter Spaziergang", backwards=True)
        for index in range(30):
            self.track(index + 20, f"Andere Strecke {index}", day=1, shift=(index + 1) / 10)
        newest = self.track(2, "Neuster Spaziergang", day=2, shift=0.0002)
        detour = self.track(3, "Strecke mit Umweg", day=1, bend=0.004)
        self.track(4, "Fremder Spaziergang", day=3, owner=self.other.user)
        TrackVacationAssignment.objects.create(track=old)

        with (
            CaptureQueriesContext(connection) as queries,
            patch("tracks.groups.similar_route", wraps=similar_route) as compare,
        ):
            response = self.client.get(reverse("tracks:overview"))
        track_queries = [query["sql"] for query in queries if 'FROM "tracks_track"' in query["sql"]]
        self.assertEqual(len(track_queries), 1)
        self.assertLessEqual(compare.call_count, 3)
        self.assertNotIn('"original_gpx"', track_queries[0])
        self.assertNotIn('"segments"', track_queries[0])
        self.assertContains(response, "33 importierte Aufzeichnungen")
        self.assertContains(response, "2 ähnliche Aufzeichnungen")
        self.assertNotContains(response, "Fremder Spaziergang")
        self.assertEqual(response.context["page"].object_list[0], [newest, old])
        self.assertNotIn(detour, response.context["page"].object_list[0])
        html = response.content.decode()
        for track in (newest, old):
            link = reverse("tracks:detail", args=[track.pk])
            self.assertContains(response, link)
        self.assertLess(
            html.index(reverse("tracks:detail", args=[newest.pk])),
            html.index(reverse("tracks:detail", args=[old.pk])),
        )
        self.assertContains(response, '<details class="track-group">')
        self.assertNotContains(self.client.get(reverse("tracks:overview"), {"seite": "2"}), old.title)

    def test_backfill_derives_samples_from_legacy_rows(self):
        track = self.track(1, "Alter Import")
        expected = track.route_sample
        Track.objects.filter(pk=track.pk).update(route_sample=[])

        migration = import_module("tracks.migrations.0003_group_tracks_and_mark_automatic_assignments")
        with CaptureQueriesContext(connection) as queries:
            migration.backfill_route_samples(apps, SimpleNamespace(connection=connection))
        self.assertTrue(expected)
        self.assertTrue(all('"original_gpx"' not in query["sql"] for query in queries))
        track.refresh_from_db()
        self.assertEqual(track.route_sample, expected)
        self.assertEqual(track.original_gpx, b"<gpx/>")
