from datetime import date, datetime, timezone
from unittest import skipUnless
from unittest.mock import patch
import uuid

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account

from .location_diary import diary_map
from .models import TimelinePoint, TimelineRecord


DAY = date(2026, 3, 29)


@skipUnless(apps.is_installed("lunch"), "Lunch module is disabled")
class LocationDiaryMapTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user(username="location-owner")
        cls.account = Account.objects.create(user=cls.owner)
        cls.other = Account.objects.create(user=users.create_user(username="other-location-owner"))

    def sample(self, timestamp, latitude=49.0, accuracy=10, account=None):
        return apps.get_model("lunch", "LocationDiaryPoint").objects.create(
            account=account or self.account, point_id=uuid.uuid4(),
            recorded_at=datetime.fromisoformat(timestamp).astimezone(timezone.utc),
            latitude=latitude, longitude=9, accuracy=accuracy,
        )

    def sign_in(self):
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()

    def test_empty_day_links_to_android_app_from_the_tools(self):
        self.sign_in()

        response = self.client.get(reverse("timeline:overview"), {"tag": DAY.isoformat()})

        self.assertFalse(response.context["map_segments"])
        android_app_url = reverse("lunch:mobile_manage")
        self.assertContains(response, '<details class="card timeline-tools" id="werkzeuge">')
        self.assertContains(
            response, f'<a class="text-link" href="{android_app_url}">Android-App</a>', html=True,
        )

    def test_daily_events_order_map_waypoints_by_actual_time(self):
        self.sample("2026-03-29T11:00:00+02:00", latitude=49)
        began = datetime.fromisoformat("2026-03-29T10:00:00+02:00")
        record = TimelineRecord.objects.create(
            owner=self.owner, kind="visit", local_start=DAY, local_end=DAY, sha256="e" * 64,
            started_at=began, ended_at=began,
        )
        TimelinePoint.objects.create(record=record, ordinal=0, latitude=40, longitude=7, observed_at=began)
        self.sign_in()
        response = self.client.get(reverse("timeline:overview"), {"tag": DAY.isoformat()})
        self.assertEqual([(event["title"], event["point"]) for event in response.context["events"]], [
            ("Aufenthalt", [40, 7]), ("Standortspur", [49, 9]),
        ])
        self.assertContains(response, 'data-timeline-event="0"')
        self.assertContains(response, 'data-timeline-event="1"')
        self.assertContains(response, 'aria-current="date"', count=1)
        self.assertContains(response, 'id="timeline-events-data"')
        if apps.is_installed("health"):
            self.assertEqual(response.headers["X-Rainer-Private"], "1")

    @skipUnless(apps.is_installed("vacations"), "Reisen sind deaktiviert.")
    def test_day_navigation_retains_owned_trip_context_only(self):
        from vacations.models import Vacation, VacationSource

        def trip(owner, name):
            source = VacationSource.objects.create(owner=owner, title=name, checksum="a" * 64)
            return Vacation.objects.create(source=source, first_line=1, last_line=1, destination=name, start_date=DAY)

        owned = trip(self.owner, "Eigene Reise")
        foreign = trip(self.other.user, "Fremde Reise")
        self.sign_in()
        url = reverse("timeline:overview")
        response = self.client.get(url, {"tag": DAY.isoformat(), "reise": owned.pk})
        return_url = reverse("vacations:detail", args=[owned.pk])
        self.assertContains(response, f'href="{return_url}?tag={DAY.isoformat()}#reisetage"')
        self.assertContains(response, f'href="?tag=2026-03-30&amp;reise={owned.pk}" rel="next"')

        response = self.client.get(url, {"tag": DAY.isoformat(), "reise": foreign.pk})
        self.assertFalse(response.context["from_trip"])
        self.assertNotContains(response, "Fremde Reise")
        self.assertNotContains(response, f"reise={foreign.pk}")

    def test_map_splits_route_and_keeps_saved_samples(self):
        self.sample("2026-03-29T10:00:00+02:00", accuracy=5)
        self.sample("2026-03-29T10:05:00+02:00", latitude=49.0001)
        self.sample("2026-03-29T10:10:00+02:00", latitude=49.0002)
        spike = self.sample("2026-03-29T10:11:00+02:00", latitude=50)
        self.sample("2026-03-29T10:12:00+02:00", latitude=49.0003)
        uncertain = self.sample("2026-03-29T10:25:00+02:00", accuracy=101)
        self.sample("2026-03-29T11:00:00+02:00", latitude=49.02)

        geometry, limited, diary = diary_map(self.owner, DAY)
        self.assertEqual(geometry, [
            [[49, 9], [49.0001, 9], [49.0002, 9]],
            [[49.0003, 9]], [[49.02, 9]],
        ])
        self.assertFalse(limited)
        self.assertEqual(diary["points"][0][0]["accuracy"], 5)
        self.assertEqual(diary["excluded"], 2)
        self.assertEqual(len(diary["gaps"]), 2)
        self.assertEqual(len(diary["stays"]), 1)
        self.assertEqual(diary["stays"][0]["coordinates"], [49, 9])
        spike.refresh_from_db()
        uncertain.refresh_from_db()
        self.assertEqual((spike.latitude, uncertain.accuracy), (50, 101))

    def test_day_page_combines_owned_points_with_google_and_clips_at_local_midnight(self):
        self.sample("2026-03-28T22:59:59+00:00", latitude=48)
        self.sample("2026-03-28T23:00:00+00:00")
        self.sample("2026-03-29T22:00:00+00:00", latitude=50)
        self.sample("2026-03-29T12:00:00+00:00", latitude=51, account=self.other)
        record = TimelineRecord.objects.create(
            owner=self.owner, kind="visit", local_start=DAY, local_end=DAY, sha256="d" * 64,
        )
        TimelinePoint.objects.create(record=record, ordinal=0, latitude=40, longitude=7)
        self.sign_in()

        response = self.client.get(reverse("timeline:overview"), {"tag": DAY.isoformat()})
        self.assertEqual(response.context["map_segments"], [[[40, 7]], [[49, 9]]])
        self.assertContains(response, "Standorttagebuch")
        self.assertContains(response, "timeline-source-google")
        self.assertContains(response, "timeline-source-diary")

        response = self.client.get(reverse("timeline:overview"))
        self.assertEqual(response.context["day"], date(2026, 3, 30))
        self.assertEqual(response.context["map_segments"], [[[50, 9]]])

    def test_track_retains_stationary_and_return_fixes_in_time_order(self):
        for minute, latitude in [(15, 49), (5, 49), (10, 49.002), (0, 49)]:
            self.sample(f"2026-03-29T10:{minute:02}:00+02:00", latitude=latitude)
        geometry, limited, diary = diary_map(self.owner, DAY)
        self.assertFalse(limited)
        self.assertEqual(geometry, [[[49, 9], [49, 9], [49.002, 9], [49, 9]]])
        self.assertEqual([p["time"][:5] for p in diary["points"][0]],
                         ["10:00", "10:05", "10:10", "10:15"])

    def test_only_bridge_missing_fixes_within_one_recording(self):
        session = uuid.uuid4()
        for stamp, missed, recording in [
            ("10:00", False, session), ("10:10", True, session),
            ("11:05", False, session), ("11:06", False, uuid.uuid4()),
        ]:
            point = self.sample(f"2026-03-29T{stamp}:00+02:00")
            point.session_id = recording
            point.missed = missed
            point.save()
        geometry, _, diary = diary_map(self.owner, DAY)
        self.assertEqual([len(segment) for segment in geometry], [1, 1, 1, 1])
        self.assertEqual([gap["connected"] for gap in diary["gaps"]], [True, True, False])
        self.assertEqual(diary["stays"], [])

    def test_mobile_sync_adds_android_source_only_for_actual_points(self):
        self.sign_in()
        code = self.client.post(reverse("lunch:mobile_manage"), secure=True).context["pairing_code"]
        token = self.client.post(
            reverse("lunch:mobile_pair"), {"code": code}, content_type="application/json", secure=True,
        ).json()["token"]
        recording = str(uuid.uuid4())
        point = {
            "id": str(uuid.uuid4()), "session": recording, "lat": 49.0, "lon": 9.0,
            "accuracy": 8, "time": int(datetime(2026, 3, 29, 10, tzinfo=timezone.utc).timestamp()*1000),
        }
        fix = {
            "id": str(uuid.uuid4()), "session": recording, "point": point["id"],
            "time": point["time"], "duration_ms": 3200, "battery": 81, "plugged": False,
            "mode": "live", "result": "first_fix", "accuracy": 8, "target_m": 20, "interval_s": 1,
        }
        failed = dict(fix, id=str(uuid.uuid4()), mode="periodic", result="timeout",
                      duration_ms=40000, point=None, accuracy=None, interval_s=300)

        def upload(name, payload):
            return self.client.post(
                reverse("lunch:mobile_" + name), payload, content_type="application/json",
                headers={"Authorization": "Bearer " + token}, secure=True,
            ).json()

        self.assertEqual(upload("measurements", {"measurements": [fix, failed]}),
                         {"measurement_ids": [fix["id"], failed["id"]]})
        self.assertEqual(diary_map(self.owner, DAY)[0], [])
        self.assertEqual(upload("diary", {"diary": [point]}), {"diary_ids": [point["id"]]})
        response = self.client.get(reverse("timeline:overview"), {"tag": DAY.isoformat()})
        self.assertContains(response, "Android · Standorttagebuch")
        self.assertContains(response, "Messdauer")
        self.assertEqual(response.context["map_segments"], [[[49, 9]]])
        self.assertEqual(diary_map(self.other.user, DAY)[0], [])

    def test_stationary_samples_tolerate_delayed_fixes(self):
        for stamp in ("10:00:00", "10:15:25", "10:31:00"):
            self.sample(f"2026-03-29T{stamp}+02:00")
        _, _, diary = diary_map(self.owner, DAY)
        self.assertEqual(len(diary["stays"]), 1)
        self.assertEqual(diary["gaps"], [])

    def test_diary_map_sets_limit_when_more_rows_exist(self):
        self.sample("2026-03-29T10:00:00+02:00")
        self.sample("2026-03-29T10:01:00+02:00")
        with patch("timeline.location_diary.POINT_LIMIT", 1):
            geometry, limited, _ = diary_map(self.owner, DAY)
        self.assertEqual(geometry, [[[49, 9]]])
        self.assertTrue(limited)
