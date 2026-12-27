from datetime import UTC, date, datetime
from unittest import SkipTest

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase
from core.tests.profiles import full_account

if not apps.is_installed("tracks"):
    raise SkipTest("Tracks sind in diesem Lauf deaktiviert.")

from .hike_matching import suggestions
from .models import Track


class HikeMatchingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user("hike-matching-owner")
        full_account(user=cls.owner)
        cls.other_owner = users.create_user("hike-matching-other-owner")
        cls.sample = [[0, index * .004] for index in range(33)]
        cls.reference = cls.make_track("reference", cls.sample)

    @classmethod
    def make_track(cls, source_id, sample, *, owner=None, started_at=None):
        return Track.objects.create(
            owner=owner or cls.owner,
            source_id=source_id,
            source_sha256="a" * 64,
            original_gpx=b"<gpx/>",
            title=source_id,
            started_at=started_at,
            point_count=len(sample),
            valid_point_count=len(sample),
            segments=[sample],
            route_sample=sample,
            distance_m=14_000,
            quality_issues={},
            analysis_version=1,
        )

    def test_tracks_can_match_with_different_endpoints_and_directions(self):
        # The routes share 25 of 33 points, and each has a different start and finish.
        shifted = [[0, index * .004] for index in range(8, 41)][::-1]
        candidate = self.make_track("shared", shifted, started_at=datetime(2026, 8, 1, 23, tzinfo=UTC))
        self.make_track("one-sided", [self.sample[0]] * 33)
        self.make_track("below-threshold", [[0, index * .004] for index in range(11, 44)])
        self.make_track("other-owner", self.sample, owner=self.other_owner)
        self.assertEqual(suggestions(self.reference), [
            {"track": candidate, "day": date(2026, 8, 2), "score": 76},
        ])

    def test_route_near_antimeridian_matches_across_seam(self):
        reference = self.make_track("seam-ref", [[index * .004, 179.999] for index in range(33)])
        other_side = self.make_track("seam-match", [[index * .004, -179.999] for index in range(33)])
        self.assertEqual(suggestions(reference), [{"track": other_side, "day": None, "score": 100}])

    def test_reference_without_route_sample_has_no_suggestions(self):
        self.assertEqual(suggestions(self.make_track("empty", [])), [])

    def timeline_points(self, owner, instant, indices, digest):
        record_model = apps.get_model("timeline", "TimelineRecord")
        point_model = apps.get_model("timeline", "TimelinePoint")
        record = record_model.objects.create(
            owner=owner, kind="timelinePath", sha256=digest * 64,
            started_at=instant.replace(hour=21), local_start=instant.date(),
        )
        point_model.objects.bulk_create([
            point_model(
                record=record, ordinal=ordinal, latitude=self.sample[index][0],
                longitude=self.sample[index][1], observed_at=instant,
            )
            for ordinal, index in enumerate(indices)
        ])

    def test_timeline_uses_point_dates_and_excludes_days_with_own_track_starts(self):
        if not apps.is_installed("timeline"):
            self.skipTest("Timeline ist in diesem Lauf deaktiviert.")

        # Both sets of points fall on August 2 in Vienna, across a UTC day boundary.
        first = datetime(2026, 8, 1, 23, tzinfo=UTC)
        second = datetime(2026, 8, 2, 0, tzinfo=UTC)
        self.timeline_points(self.owner, first, range(14), "a")
        self.timeline_points(self.owner, second, range(14, 23), "b")
        self.make_track("foreign-same-day", [], owner=self.other_owner, started_at=first)

        own_track_day = datetime(2026, 8, 3, 23, tzinfo=UTC)
        self.timeline_points(self.owner, own_track_day, range(33), "c")
        self.make_track("own-same-day", [], started_at=own_track_day)
        self.timeline_points(self.other_owner, datetime(2026, 8, 5, 23, tzinfo=UTC), range(33), "d")
        self.timeline_points(self.owner, datetime(2026, 8, 6, 23, tzinfo=UTC), range(22), "e")

        self.assertEqual(suggestions(self.reference), [
            {"track": None, "day": date(2026, 8, 2), "score": 70},
        ])
