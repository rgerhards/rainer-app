from datetime import date, datetime, timezone
from io import BytesIO, StringIO
from unittest import SkipTest, skipUnless
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from accounts.models import Account

if not apps.is_installed("vacations"):
    raise SkipTest("Urlaubshistorie ist in diesem Lauf deaktiviert.")

from .models import Accommodation, Stay, Vacation, VacationSource
from .world_map import HEIGHT, WIDTH, WORLD, _map_data, _render, _view, map_for_owner


class VacationWorldMapTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = Account.objects.create(user=users.create_user("weltkarte"))
        cls.other = Account.objects.create(user=users.create_user("andere-weltkarte"))
        source = VacationSource.objects.create(owner=cls.owner.user, title="Quelle", checksum="a" * 64)
        cls.trip = Vacation.objects.create(source=source, first_line=1, last_line=1, year=1980)
        cls.detail = reverse("vacations:detail", args=[cls.trip.pk])
        cls.overview = reverse("vacations:overview")

    def login(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def test_map_spans_all_years_and_only_contains_owned_travel_places(self):
        self.trip.destination = "Alter Reiseort"
        self.trip.save(update_fields=["destination"])
        self.trip.stops.create(name="Alter Reiseort", latitude=50, longitude=10)
        recent = Vacation.objects.create(
            source=self.trip.source, first_line=2, last_line=2, year=2025,
            start_date=date(2025, 6, 2), destination="Neuere Reise",
        )
        accommodation = Accommodation.objects.create(
            owner=self.owner.user, name="Hotel Suchname", latitude=51, longitude=11,
        )
        Stay.objects.create(vacation=recent, accommodation=accommodation)
        hidden_source = VacationSource.objects.create(owner=self.other.user, title="Andere", checksum="f" * 64)
        hidden = Vacation.objects.create(source=hidden_source, first_line=1, last_line=1, destination="Privater Ort")
        hidden.stops.create(name="Privater Ort", latitude=48, longitude=8)
        duplicate = Vacation.objects.create(
            source=self.trip.source, first_line=3, last_line=3, destination="Dublette",
            status=Vacation.Status.DUPLICATE,
        )
        duplicate.stops.create(name="Dublette", latitude=49, longitude=9)
        planned = Vacation.objects.create(
            source=self.trip.source, first_line=4, last_line=4, destination="Geplant", start_date=date(2099, 1, 1),
        )
        planned.stops.create(name="Geplant", latitude=52, longitude=9)

        self.login(self.owner)
        page = self.client.get(self.overview, {"q": "Suchname", "year": 2025})
        self.assertEqual(page.context["entries"], [recent])
        self.assertEqual(page.context["latest_trip"], recent)
        self.assertCountEqual(
            [(place["id"], place["year"], place["kind"]) for place in page.context["world_map_places"]],
            [(self.trip.pk, 1980, "manual"), (recent.pk, 2025, "base")],
        )
        self.assertContains(page, 'id="travel-world-places"')
        self.assertContains(page, "Karte vergrößern")
        self.assertContains(page, 'data-world-zoom="fit"')
        self.assertContains(page, 'data-world-zoom="reset"')
        self.assertNotContains(page, "Privater Ort")
        self.assertIn("no-store", page.headers["Cache-Control"])

        self.login(self.other)
        page = self.client.get(self.overview)
        self.assertEqual([place["id"] for place in page.context["world_map_places"]], [hidden.pk])

    def test_private_image_refreshes_for_added_edited_and_removed_manual_locations(self):
        self.login(self.owner)
        overview = self.client.get(self.overview)
        original = overview.context["world_map"]
        self.assertNotContains(overview, "data-world-inline")
        self.assertEqual(original.manual_count, 0)
        data = {"action": "add-stop", "name": "Testort", "latitude": 51.4, "longitude": 7.1}
        self.assertEqual(self.client.post(self.detail, data).status_code, 302)
        manually_located = self.client.get(self.overview).context["world_map"]
        self.assertEqual(manually_located.manual_count, 1)
        self.assertNotEqual(manually_located.revision, original.revision)

        url = reverse("vacations:world_map_image", args=[manually_located.revision])
        response = self.client.get(url)
        self.assertEqual(response.headers["Content-Type"], "image/png")
        self.assertIn("no-store", response.headers["Cache-Control"])
        with Image.open(BytesIO(response.content)) as image:
            self.assertEqual(image.size, (960, 500))
        with patch("vacations.world_map._render") as renderer:
            self.assertContains(self.client.get(self.overview), url)
            renderer.assert_not_called()
        self.login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertIsNone(self.client.get(self.overview).context["world_map"])

        self.login(self.owner)
        stop = self.trip.stops.get()
        edit = f"{self.detail}?ort={stop.pk}"
        self.assertContains(self.client.get(edit), "Reiseort bearbeiten")
        self.client.post(edit, data | {"longitude": 16.4})
        self.assertEqual(self.trip.stops.count(), 1)
        edited = self.client.get(self.overview).context["world_map"]
        self.assertNotEqual(edited.revision, manually_located.revision)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.post(self.detail, {"action": "remove-stop", "stop_id": stop.pk})
        self.assertEqual(self.client.get(self.overview).context["world_map"].revision, original.revision)
        self.trip.source.delete()
        self.assertEqual(map_for_owner(self.owner.user).trip_count, 0)

    @skipUnless(apps.is_installed("tracks"), "Tracks sind in diesem Lauf deaktiviert.")
    def test_manual_location_overrides_track_and_ambiguous_automatic_assignment_is_omitted(self):
        from tracks.models import Track, TrackVacationAssignment

        trip_day = date(2025, 6, 8)
        self.trip.start_date = self.trip.end_date = trip_day
        self.trip.save(update_fields=["start_date", "end_date"])
        coords = [[51.2, 7.4], [51.3, 7.5]]
        track = Track.objects.create(
            owner=self.owner.user, source_id="test", source_sha256="b" * 64,
            started_at=datetime(2025, 6, 8, 12, tzinfo=timezone.utc), point_count=2, valid_point_count=2,
            original_gpx=b"", route_sample=coords, segments=[coords], distance_m=1,
            analysis_version=1, quality_issues={},
        )
        TrackVacationAssignment.objects.create(track=track, vacation=self.trip, automatic=True)
        out = StringIO()
        call_command("refresh_vacation_world_map", self.owner.user.username, stdout=out)
        self.assertIn("1/1 Reisen mit Ortsbeleg", out.getvalue())
        tracked = map_for_owner(self.owner.user)
        self.assertEqual(tracked.track_count, 1)
        track.route_sample = [coords[0], [52.0, 8.0], coords[-1]]
        track.save(update_fields=["route_sample"])
        self.assertEqual(_map_data(self.owner.user)[-1], [tuple(point) for point in coords])
        self.assertEqual(map_for_owner(self.owner.user).revision, tracked.revision)

        stop = self.trip.stops.create(name="Korrigierter Ort", latitude=6, longitude=12)
        overwritten = map_for_owner(self.owner.user)
        self.assertEqual((overwritten.manual_count, overwritten.track_count), (1, 0))
        stop.delete()
        self.assertEqual(map_for_owner(self.owner.user).revision, tracked.revision)

        overlap = Vacation.objects.create(
            source=self.trip.source, first_line=2, last_line=2, start_date=trip_day, end_date=trip_day,
        )
        ambiguous = map_for_owner(self.owner.user)
        self.assertEqual((ambiguous.trip_count, ambiguous.track_count), (2, 0))
        overlap.delete()
        track.ended_at = datetime(2025, 6, 9, 12, tzinfo=timezone.utc)
        track.save(update_fields=["ended_at"])
        self.assertEqual(map_for_owner(self.owner.user).track_count, 0)
        track.delete()
        self.assertEqual(map_for_owner(self.owner.user).track_count, 0)


class VacationWorldMapViewTests(TestCase):
    def assertInside(self, view, lat, lon, margin=0):
        x, y = view.project(lat, lon)
        self.assertTrue(margin <= x <= WIDTH - margin and margin <= y <= HEIGHT - margin, (lat, lon, x, y))

    def test_view_fits_all_places_instead_of_whole_world(self):
        places = [(51.45, 7.01), (39.57, 2.65), (60.39, 5.32)]
        view = _view(places)
        self.assertIsNot(view, WORLD)
        for lat, lon in places:
            self.assertInside(view, lat, lon, margin=40)
        west, east = view.lon_range()
        south, north = view.lat_range()
        self.assertLess(east - west, 90)
        self.assertLess(north - south, 60)

    def test_single_place_is_centered_with_minimum_surroundings(self):
        view = _view([(51.45, 7.01)])
        self.assertEqual(view.project(51.45, 7.01), (WIDTH // 2, HEIGHT // 2))
        west, east = view.lon_range()
        self.assertGreaterEqual(east - west, 30)
        self.assertLess(east - west, 60)

    def test_view_stays_within_world_and_falls_back_when_places_span_it(self):
        polar = _view([(85.0, 0.0)])
        self.assertLessEqual(polar.lat_range()[1], 90)
        self.assertInside(polar, 85.0, 0.0)
        self.assertIs(_view([(-33.9, 151.2), (61.2, -149.9)]), WORLD)
        self.assertIs(_view([]), WORLD)

    def test_render_keeps_image_size_and_marks_place(self):
        image = Image.open(BytesIO(_render([(51.45, 7.01)], [])))
        self.assertEqual(image.size, (WIDTH, HEIGHT))
        self.assertEqual(image.convert("RGB").getpixel((WIDTH // 2, HEIGHT // 2)), (0x94, 0x3D, 0x22))
