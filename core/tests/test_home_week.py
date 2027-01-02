from datetime import date, datetime, timedelta, timezone
from unittest import mock, skipUnless

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse

from accounts.models import Account
from core.home_week import FIRST_HOME_DAY, LAST_HOME_DAY, home_week


class HomeWeekCalendarTests(SimpleTestCase):
    def test_calendar_has_seven_days_and_includes_future(self):
        today = date(2026, 12, 31)
        day = date(2027, 1, 1)
        week = home_week(RequestFactory().get("/"), today, day, set())
        self.assertEqual(week["first"], date(2026, 12, 28))
        self.assertEqual(week["last"], date(2027, 1, 3))
        self.assertEqual(len(week["days"]), 7)
        self.assertTrue(week["days"][3]["today"])
        self.assertTrue(week["days"][4]["selected"])
        self.assertTrue(week["days"][4]["future"])
        self.assertEqual(week["recorded_days"], 0)
        self.assertEqual(week["previous"], date(2026, 12, 25))
        self.assertEqual(week["next"], date(2027, 1, 8))

    def test_calendar_respects_date_limits(self):
        request = RequestFactory().get("/")
        self.assertIsNone(home_week(request, FIRST_HOME_DAY, FIRST_HOME_DAY, set())["previous"])
        week = home_week(request, LAST_HOME_DAY, LAST_HOME_DAY, set())
        self.assertIsNone(week["next"])
        self.assertFalse(week["days"][-1]["available"])


@skipUnless(apps.is_installed("rain") and apps.is_installed("timeline"), "Regen und Zeitachse erforderlich")
class HomeWeekRainTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("weather")
        self.account = Account.objects.create(user=self.user, module_keys=["timeline", "rain"])
        self.client.force_login(self.user)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()

    def add_rain(self, rain_day, amount):
        from rain.models import Measurement

        measured_at = datetime.combine(rain_day + timedelta(days=1), datetime.min.time(), timezone.utc)
        Measurement.objects.create(owner=self.user, measured_at=measured_at, amount=amount)

    def test_completed_calendar_days_have_rain_on_dashboard_and_preview(self):
        today = date(2027, 1, 8)
        for day, amount in [(4, "0"), (6, "1.25"), (7, "3.75"), (8, "19.25")]:
            self.add_rain(date(2027, 1, day), amount)

        with mock.patch("core.dashboard.timezone") as clock:
            clock.localdate.return_value = today
            home = self.client.get(reverse("home"))
            preview = self.client.get(reverse("week_preview"), {"tag": today.isoformat()})

        self.assertEqual(home.context["cards"], [])
        for page in [home, preview]:
            self.assertContains(page, "Bewegung und Regen")
            self.assertContains(page, 'class="home-week__rain"', count=3)
            self.assertContains(page, "0 Millimeter Regen")
            self.assertContains(page, "1,25 Millimeter Regen")
            self.assertContains(page, "3,75 Millimeter Regen")
            self.assertNotContains(page, "19,25")

    def test_recent_rain_remains_visible_across_week_boundary(self):
        self.add_rain(date(2027, 1, 2), "1.25")
        self.add_rain(date(2027, 1, 3), "3.75")
        self.add_rain(date(2027, 1, 4), "4.25")
        with mock.patch("core.dashboard.timezone") as clock:
            clock.localdate.return_value = date(2027, 1, 4)
            monday = self.client.get(reverse("home"))
            previous = self.client.get(reverse("home"), {"tag": "2027-01-03"})
            clock.localdate.return_value = date(2027, 1, 5)
            tuesday = self.client.get(reverse("home"))

        self.assertNotContains(monday, 'class="home-week__rain"')
        self.assertContains(monday, "<span><time datetime=\"2027-01-02\">2.1.</time> · 1,25 mm</span>", html=True)
        self.assertContains(monday, "<span><time datetime=\"2027-01-03\">3.1.</time> · 3,75 mm</span>", html=True)
        self.assertContains(tuesday, "4,25 Millimeter Regen")
        self.assertContains(tuesday, 'class="home-week__recent-rain"')
        self.assertNotContains(tuesday, "1,25 mm")
        self.assertContains(previous, 'class="home-week__rain"', count=2)
        self.assertNotContains(previous, 'class="home-week__recent-rain"')

    def test_rain_depends_on_module_access_and_keeps_optional_card(self):
        today = date(2027, 1, 8)
        self.add_rain(today - timedelta(days=1), "3.75")
        self.client.post(reverse("dashboard_settings"), {
            "layout": "full", "modules": ["timeline", "rain"], "options": ["rain.latest"],
        })
        with mock.patch("core.dashboard.timezone") as clock:
            clock.localdate.return_value = today
            enabled = self.client.get(reverse("home"))
            self.account.module_keys = ["timeline"]
            self.account.save(update_fields=["module_keys"])
            disabled = self.client.get(reverse("home"))

        self.assertContains(enabled, "3,75 Millimeter Regen")
        self.assertEqual([card["value"] for card in enabled.context["cards"]], ["3,75 mm"])
        self.assertContains(disabled, '<h2 id="home-week-title">Bewegung</h2>', html=True)
        self.assertNotContains(disabled, 'class="home-week__rain"')
        self.assertEqual(disabled.context["cards"], [])


@skipUnless(apps.is_installed("tracks") and apps.is_installed("timeline"), "Tracks und Zeitachse erforderlich")
class HomeWeekDistanceTests(TestCase):
    def test_confirmed_hike_replaces_overlapping_diary_and_counts_once(self):
        from timeline.mode_models import MovementDay
        from tracks.models import Hike, HikeVisit, Track

        user = get_user_model().objects.create_user("walker")
        other = get_user_model().objects.create_user("other")
        day = date(2026, 12, 23)
        beginning = datetime(2026, 12, 23, 9, tzinfo=timezone.utc)

        def instant(hour):
            return beginning + timedelta(hours=hour)

        def section(start, end, mode, distance, **extra):
            return {
                "start": int(instant(start).timestamp() * 1000),
                "end": int(instant(end).timestamp() * 1000),
                "mode": mode,
                "distance_m": distance,
                **extra,
            }

        def track(owner, source_id, start, end, distance):
            return Track.objects.create(
                owner=owner, source_id=source_id, source_sha256="b" * 64, original_gpx=b"<gpx/>",
                started_at=instant(start), ended_at=instant(end), distance_m=distance, segments=[],
                quality_issues={}, point_count=5, valid_point_count=5, analysis_version=1,
            )

        walked = track(user, "walked", 1, 3, 5000)
        rejected = track(user, "rejected", 5, 6, 9000)
        private_track = track(other, "private", 6, 7, 15000)
        hike = Hike.objects.create(owner=user, standard_track=walked, name="Waldweg")
        another = Hike.objects.create(owner=user, standard_track=rejected, name="Rundweg")
        HikeVisit.objects.create(hike=hike, track=walked, confirmed=True)
        partial = track(user, "partial", 0.9, 2, 1800)
        HikeVisit.objects.create(hike=hike, track=partial, confirmed=True)
        HikeVisit.objects.create(hike=another, track=walked, confirmed=True)
        HikeVisit.objects.create(hike=hike, track=rejected, confirmed=False)
        HikeVisit.objects.create(hike=hike, track=private_track, confirmed=True)
        HikeVisit.objects.create(hike=hike, timeline_day=day - timedelta(days=1), confirmed=True)
        MovementDay.objects.create(owner=user, day=day, segments=[
            section(0, 1, "car", 3000, map_uncertain=False, matched_distance_m=4000),
            section(1, 2, "foot", 4000),
            section(3, 4, "foot", 1000),
            section(4, 5, "unknown", 300),
        ])
        MovementDay.objects.create(owner=other, day=day, segments=[section(0, 1, "car", 50000)])
        MovementDay.objects.create(owner=user, day=day - timedelta(days=1), segments=[
            section(-25, -24, "foot", 0),
        ])
        request = RequestFactory().get("/")
        request.user = user
        week = home_week(request, day, day, {"tracks", "timeline"})
        self.assertEqual(week["summaries"], [
            {"label": "Woche", "total": 10.3, "walk": 6, "hike": 5},
            {"label": "Ausgewählter Tag", "total": 10.3, "walk": 6, "hike": 5},
        ])
        self.assertEqual(week["recorded_days"], 2)
        self.assertTrue(week["hike_missing"])
        self.assertEqual(week["days"][0]["total"], None)
        self.assertEqual(week["days"][1]["total"], 0)
