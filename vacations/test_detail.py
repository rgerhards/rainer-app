import json
import re
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from io import BytesIO
from unittest import SkipTest, skipUnless
from unittest.mock import patch

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from PIL import Image

from accounts.models import Account

if not apps.is_installed("vacations"):
    raise SkipTest("Urlaubshistorie ist in diesem Lauf deaktiviert.")

from .models import Vacation, VacationSource


def image_upload(color, image_format="PNG"):
    raw = BytesIO()
    image = Image.new("RGB", (4, 3), color)
    exif = image.getexif()
    exif[274] = 6  # Rotate 90° clockwise.
    exif[270] = "Private EXIF"
    image.save(raw, format=image_format, exif=exif)
    # Treat bytes as authoritative, regardless of browser-supplied filename and MIME type.
    return SimpleUploadedFile("upload.data", raw.getvalue(), content_type="application/octet-stream")


class VacationDetailTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = Account.objects.create(user=users.create_user("reisen"))
        cls.other = Account.objects.create(user=users.create_user("andere-reisen"))
        source = VacationSource.objects.create(
            owner=cls.owner.user, title="Quelle", text="Reise", checksum="a" * 64,
        )
        cls.vacation = Vacation.objects.create(source=source, first_line=1, last_line=1, destination="Rundreise")
        cls.detail_url = reverse("vacations:detail", args=[cls.vacation.pk])

    def login(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def upload(self, photo):
        return self.client.post(self.detail_url, {"action": "upload-photo", "photo": photo})

    def test_long_trip_restores_selected_day_and_week(self):
        self.login(self.owner)
        self.vacation.start_date = date(2026, 1, 1)
        self.vacation.end_date = date(2026, 1, 18)
        self.vacation.save()
        response = self.client.get(self.detail_url, {"tag": "2026-01-16"})
        self.assertEqual(response.context["trip_page"], 3)
        self.assertEqual(len(response.context["trip_days"]), 4)
        if "timeline" in settings.APP_MODULES:
            self.assertContains(response, f'?tag=2026-01-16&amp;reise={self.vacation.pk}')
            day = self.client.get(reverse("timeline:overview"), {"tag": "2026-01-16", "reise": self.vacation.pk})
            self.assertContains(day, self.detail_url + "?tag=2026-01-16#reisetage")
            other = self.client.get(reverse("timeline:overview"), {"tag": "2026-01-20", "reise": self.vacation.pk})
            self.assertIsNone(other.context["trip"])
        self.assertEqual(self.client.get(self.detail_url, {"woche": "9" * 5000}).context["trip_page"], 1)

    def test_trip_sections_keep_legacy_links_and_show_stay_as_a_row(self):
        from .models import Accommodation, Stay

        self.login(self.owner)
        response = self.client.get(self.detail_url)
        self.assertContains(response, 'href="#reiseuebersicht"')
        self.assertContains(response, 'href="#reiseorte"')
        self.assertContains(response, 'href="#reisebilder"')
        self.assertContains(response, 'id="unterkuenfte"')
        self.assertContains(response, 'id="reiseort-bearbeiten"')
        self.assertContains(response, "Noch keine Unterkunft zugeordnet.")

        accommodation = Accommodation.objects.create(owner=self.owner.user, name="Test-Hotel", location="Küstenort")
        stay = Stay.objects.create(vacation=self.vacation, accommodation=accommodation, apartment="Wohnung Süd")
        response = self.client.get(self.detail_url)
        self.assertContains(response, f'class="vacation-stay-link" href="{reverse("vacations:stay", args=[stay.pk])}"')
        self.assertContains(response, "Wohnung Süd · Küstenort")
        self.assertNotContains(response, 'class="vacation-stay-thumbnail"')

    @skipUnless("purchases" in settings.APP_MODULES, "Einkäufe sind deaktiviert.")
    def test_trip_lists_own_visits_without_receipts(self):
        from purchases.models import Restaurant, RestaurantVisit

        self.login(self.owner)
        for account, name in [(self.owner, "Testlokal"), (self.other, "Fremdes Lokal")]:
            restaurant = Restaurant.objects.create(owner=account.user, name=name)
            RestaurantVisit.objects.create(restaurant=restaurant, vacation=self.vacation, day=date(2025, 6, 12))
        response = self.client.get(self.detail_url)
        self.assertContains(response, "Testlokal")
        self.assertNotContains(response, "Fremdes Lokal")
        self.assertContains(response, "Diesem Urlaub sind keine Einkäufe zugeordnet.")

    @skipUnless("purchases" in settings.APP_MODULES, "Einkäufe sind deaktiviert.")
    def test_trip_and_home_list_restaurant_visits_separately_from_purchases(self):
        from purchases.models import Receipt, Restaurant, RestaurantVisit

        day = date(2025, 6, 12)
        linked = Restaurant.objects.create(owner=self.owner.user, name="Gasthaus am Markt")
        manual = Restaurant.objects.create(owner=self.owner.user, name="Café am Hafen")
        foreign = Restaurant.objects.create(owner=self.other.user, name="Fremdes Lokal")
        visit = RestaurantVisit.objects.create(restaurant=manual, vacation=self.vacation, day=day)
        RestaurantVisit.objects.create(restaurant=foreign, vacation=self.vacation, day=day)
        RestaurantVisit.objects.create(restaurant=manual, day=day + timedelta(days=1))

        def receipt(owner, digest, merchant, restaurant=None):
            return Receipt.objects.create(
                owner=owner, vacation=self.vacation, purchase_date=day, status=Receipt.Status.CONFIRMED,
                merchant=merchant, restaurant=restaurant, content_hash=digest * 64, pdf=b"",
            )

        linked_receipt = receipt(self.owner.user, "a", "", linked)
        dorfwirt_receipt = receipt(self.owner.user, "b", Receipt.Merchant.DORFWIRT)
        purchase = receipt(self.owner.user, "c", Receipt.Merchant.EDEKA)
        foreign_receipt = receipt(self.other.user, "d", Receipt.Merchant.COLOSSEO, foreign)
        linked_url = reverse("purchases:detail", args=[linked_receipt.pk])
        dorfwirt_url = reverse("purchases:detail", args=[dorfwirt_receipt.pk])
        manual_url = reverse("purchases:restaurant_edit", args=[manual.pk])
        purchase_url = reverse("purchases:detail", args=[purchase.pk])
        foreign_url = reverse("purchases:detail", args=[foreign_receipt.pk])

        self.login(self.owner)
        trip = self.client.get(self.detail_url)
        self.assertContains(trip, 'id="restaurantbesuche"')
        home = self.client.get(reverse("home"), {"tag": day.isoformat()})
        for page, response in (("trip", trip), ("home", home)):
            with self.subTest(page=page):
                self.assertContains(response, "Restaurantbesuche")
                names = ["Gasthaus am Markt", "Café am Hafen", "Gasthof Dorfwirt"]
                self.assertCountEqual([row["name"] for row in response.context["restaurant_visits"]], names)
                self.assertEqual(list(response.context["receipts"]), [purchase])
                for name in (*names, "EDEKA"):
                    self.assertContains(response, name)
                for detail in (linked_url, dorfwirt_url, purchase_url):
                    self.assertContains(response, f'href="{detail}#beleg"', count=1)
                self.assertContains(response, f'href="{manual_url}#visit-{visit.pk}"')
                self.assertNotContains(response, "Fremdes Lokal")
                self.assertNotContains(response, f'href="{foreign_url}#beleg"')

        for url in (linked_url, dorfwirt_url):
            with self.subTest(url=url):
                self.assertContains(self.client.get(url), f'href="{self.detail_url}#restaurantbesuche"')

    @skipUnless("purchases" in settings.APP_MODULES, "Einkäufe sind deaktiviert.")
    def test_trip_shows_only_owned_linked_receipts_and_opens_receipt_outside_merchant_filter(self):
        from purchases.models import Receipt

        self.login(self.owner)
        self.assertContains(self.client.get(self.detail_url), "Diesem Urlaub sind keine Einkäufe zugeordnet.")
        receipt = Receipt.objects.create(
            owner=self.owner.user, vacation=self.vacation, purchase_date=date(2025, 6, 12),
            merchant=Receipt.Merchant.EDEKA, receipt_number="1234", content_hash="b" * 64, pdf=b"", is_warranty=True,
        )
        Receipt.objects.create(
            owner=self.other.user, vacation=self.vacation, receipt_number="FREMD", content_hash="c" * 64, pdf=b"",
        )
        Receipt.objects.create(
            owner=self.owner.user, receipt_number="OHNEURLAUB", content_hash="d" * 64, pdf=b"",
        )
        response = self.client.get(self.detail_url)
        receipt_url = reverse("purchases:detail", args=[receipt.pk])
        self.assertContains(response, f'href="{receipt_url}#beleg"')
        self.assertContains(response, "12.06.2025 · Bon 1234")
        self.assertContains(response, "<small>Garantiebeleg</small>", count=1, html=True)
        self.assertNotContains(response, "FREMD")
        self.assertNotContains(response, "OHNEURLAUB")
        detail = self.client.get(receipt_url)
        self.assertEqual(detail.context["selected"], receipt)
        self.assertContains(detail, f'href="{self.detail_url}#einkaeufe"')

    @skipUnless("timeline" in settings.APP_MODULES, "Zeitachse ist in diesem Lauf deaktiviert.")
    def test_trip_shows_only_own_linked_flights_without_loading_samples(self):
        from timeline.models import Flight

        def flight(owner, number, flight_day, vacation=None):
            start = datetime.combine(flight_day, time(10), tzinfo=timezone.utc)
            end = datetime.combine(flight_day, time(11), tzinfo=timezone.utc)
            return Flight.objects.create(
                owner=owner, vacation=vacation, day=flight_day, origin="FRA", destination="MUC",
                number=number, callsign="TST123", icao="000abc", provider=Flight.Provider.ADSB_LOL,
                source_url="https://example.test/flight.json",
                samples=[[start.timestamp(), 50, 9, None, None], [end.timestamp(), 48, 11, None, None]],
                started_at=start, ended_at=end,
            )

        self.login(self.owner)
        self.assertNotContains(self.client.get(self.detail_url), 'id="fluege"')
        later = flight(self.owner.user, "XX456", date(2026, 9, 17), self.vacation)
        earlier = flight(self.owner.user, "XX123", date(2026, 9, 10), self.vacation)
        flight(self.other.user, "FREMD", earlier.day, self.vacation)
        flight(self.owner.user, "OHNEURLAUB", date(2026, 9, 12))

        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(self.detail_url)
        flight_queries = [query["sql"] for query in queries if f'"{Flight._meta.db_table}"' in query["sql"]]
        self.assertEqual(len(flight_queries), 1)
        self.assertNotIn('"samples"', flight_queries[0])
        self.assertContains(response, 'id="fluege"')
        self.assertContains(response, "XX123 · FRA → MUC")
        self.assertContains(response, "10.09.2026")
        self.assertEqual(list(response.context["flights"]), [earlier, later])
        timeline_url = reverse("timeline:overview")
        gpx_url = reverse("timeline:flight_gpx", args=[earlier.pk])
        self.assertContains(response, f'href="{timeline_url}?tag=2026-09-10#flight-archive"')
        self.assertContains(response, f'href="{gpx_url}"')
        self.assertNotContains(response, "FREMD")
        self.assertNotContains(response, "OHNEURLAUB")
        with self.settings(APP_MODULES=[module for module in settings.APP_MODULES if module != "timeline"]):
            self.assertNotContains(self.client.get(self.detail_url), 'id="fluege"')

    @skipUnless("timeline" in settings.APP_MODULES, "Zeitachse ist in diesem Lauf deaktiviert.")
    def test_journey_requires_login_and_owner_and_is_not_cacheable(self):
        url = reverse("vacations:journey", args=[self.vacation.pk])
        self.assertRedirects(self.client.get(url), reverse("accounts:login"), fetch_redirect_response=False)

        self.login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)

        self.login(self.owner)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.json(), {"timeline": [], "flights": [], "limited": False, "boundary_paths": False})
        self.assertEqual(self.client.post(url).status_code, 405)
        with self.settings(APP_MODULES=[module for module in settings.APP_MODULES if module != "timeline"]):
            self.assertEqual(self.client.get(url).status_code, 404)

    @skipUnless("timeline" in settings.APP_MODULES, "Zeitachse ist in diesem Lauf deaktiviert.")
    def test_journey_includes_only_own_linked_aircraft_samples_and_gaps(self):
        from timeline.models import Flight

        day = date(2026, 9, 10)
        start = datetime.combine(day, time(10), tzinfo=timezone.utc)
        coordinates = [[50, 9], [49.9, 9.1], [49, 10], [48.9, 10.1]]
        samples = [
            [start.timestamp() + offset, *point, None, None]
            for offset, point in zip((0, 30, 120, 150), coordinates)
        ]
        other_trip = Vacation.objects.create(source=self.vacation.source, first_line=1, last_line=1)
        for owner, vacation, icao, number in [
            (self.owner.user, self.vacation, "000abc", "XX123"),
            (self.owner.user, None, "000abd", "OHNEURLAUB"),
            (self.owner.user, other_trip, "000abe", "ANDERERURLAUB"),
            (self.other.user, self.vacation, "000abc", "FREMD"),
        ]:
            Flight.objects.create(
                owner=owner, vacation=vacation, day=day, origin="FRA", destination="MUC", number=number,
                icao=icao, callsign="TST123", provider=Flight.Provider.ADSB_LOL,
                source_url="https://example.test/flight.json", samples=samples,
                started_at=start, ended_at=start + timedelta(seconds=150),
            )

        self.login(self.owner)
        response = self.client.get(reverse("vacations:journey", args=[self.vacation.pk]))
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertFalse(result["limited"])
        self.assertEqual(result["timeline"], [])
        self.assertEqual(len(result["flights"]), 1)
        flight = result["flights"][0]
        self.assertEqual(flight["label"], "XX123 · FRA → MUC")
        self.assertEqual(flight["url"], f"{reverse('timeline:overview')}?tag={day.isoformat()}#flight-archive")
        self.assertEqual(flight["segments"], [coordinates[:2], coordinates[2:]])
        self.assertEqual(flight["gaps"], [[coordinates[1], coordinates[2]]])
        self.assertEqual(flight["direction"], "")

    @skipUnless("timeline" in settings.APP_MODULES, "Zeitachse ist in diesem Lauf deaktiviert.")
    def test_journey_labels_only_a_complete_unambiguous_round_trip(self):
        from timeline.models import Flight

        self.login(self.owner)
        url = reverse("vacations:journey", args=[self.vacation.pk])
        start = datetime(2026, 9, 10, 10, tzinfo=timezone.utc)

        def flight(number, origin, destination, offset, day):
            began = start + timedelta(minutes=offset)
            ended = began + timedelta(minutes=45)
            return Flight.objects.create(
                owner=self.owner.user, vacation=self.vacation, day=day, origin=origin, destination=destination,
                number=number, icao="000abc", callsign="TST123", provider=Flight.Provider.ADSB_LOL,
                source_url="https://example.test/flight.json",
                samples=[[began.timestamp(), 50, 9, None, None], [ended.timestamp(), 48, 11, None, None]],
                started_at=began, ended_at=ended,
            )

        # Enter the return first and assign the display days out of order.
        returning = flight("XX456", "MUC", "FRA", 120, start.date())
        outbound = flight("XX123", "FRA", "MUC", 0, (start + timedelta(days=1)).date())

        def directions():
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            payload = response.json()
            return [(row["label"], row["direction"]) for row in payload["flights"]], payload["limited"]

        self.assertEqual(
            directions(), ([("XX123 · FRA → MUC", "outbound"), ("XX456 · MUC → FRA", "return")], False),
        )

        for route in (("FRA", "MUC", "MUC", "STR"), ("", "MUC", "MUC", ""), ("FRA", "FRA", "FRA", "FRA")):
            with self.subTest(route=route):
                Flight.objects.filter(pk=outbound.pk).update(origin=route[0], destination=route[1])
                Flight.objects.filter(pk=returning.pk).update(origin=route[2], destination=route[3])
                self.assertEqual([direction for _, direction in directions()[0]], ["", ""])
        Flight.objects.filter(pk=outbound.pk).update(origin="FRA", destination="MUC")
        Flight.objects.filter(pk=returning.pk).update(origin="MUC", destination="FRA")
        Flight.objects.filter(pk=outbound.pk).update(ended_at=returning.started_at + timedelta(minutes=1))
        self.assertEqual([direction for _, direction in directions()[0]], ["", ""])
        Flight.objects.filter(pk=outbound.pk).update(ended_at=outbound.ended_at)

        flight("XX789", "FRA", "STR", 240, start.date())
        self.assertEqual([direction for _, direction in directions()[0]], ["", "", ""])
        with patch("vacations.places.JOURNEY_FLIGHT_POINT_LIMIT", 4):
            self.assertEqual(directions(), ([("XX123 · FRA → MUC", ""), ("XX456 · MUC → FRA", "")], True))

    def test_upload_display_remove_and_retry(self):
        self.login(self.owner)
        self.assertContains(self.client.get(reverse("vacations:overview")), self.detail_url)
        upload = image_upload("red")
        original = upload.read()
        upload.seek(0)
        self.assertRedirects(self.upload(upload), f"{self.detail_url}#reisebilder")
        self.assertRedirects(self.upload(image_upload("red")), f"{self.detail_url}#reisebilder")
        image = self.vacation.photos.get()
        self.assertEqual(bytes(image.original_image), original)
        self.assertEqual(image.checksum, sha256(original).hexdigest())
        photo_url = reverse("vacations:photo", args=[self.vacation.pk, image.pk])
        self.assertContains(self.client.get(self.detail_url), f'src="{photo_url}"')
        response = self.client.get(photo_url)
        self.assertEqual(response.headers["Content-Type"], "image/jpeg")
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertNotEqual(response.content, original)
        with Image.open(BytesIO(response.content)) as rendered:
            self.assertEqual(rendered.format, "JPEG")
            self.assertEqual(rendered.size, (3, 4))
            self.assertFalse(rendered.getexif())

        self.login(self.other)
        self.assertEqual(self.client.get(self.detail_url).status_code, 404)
        self.assertEqual(self.client.get(photo_url).status_code, 404)
        self.assertEqual(self.upload(image_upload("red")).status_code, 404)
        remove = {"action": "remove-photo", "photo_id": image.pk}
        self.assertEqual(self.client.post(self.detail_url, remove).status_code, 404)
        self.login(self.owner)
        self.assertRedirects(self.client.post(self.detail_url, remove), f"{self.detail_url}#reisebilder")
        self.assertEqual(self.client.get(photo_url).status_code, 404)

    def test_select_cover_updates_overview_and_falls_back_when_removed(self):
        self.login(self.owner)
        overview_url = reverse("vacations:overview")

        def assert_cover(photo_id):
            overview = self.client.get(overview_url)
            self.assertEqual(overview.context["entries"][0].cover_photo_id, photo_id)
            detail = self.client.get(self.detail_url)
            self.assertEqual(detail.context["cover_photo_id"], photo_id)

        assert_cover(None)
        for color in ("red", "green", "blue"):
            self.assertEqual(self.upload(image_upload(color)).status_code, 302)
        first, second, third = self.vacation.photos.all()
        assert_cover(first.pk)

        for item in (second, third, third):
            self.assertRedirects(
                self.client.post(self.detail_url, {"action": "select-cover", "photo_id": item.pk}),
                f"{self.detail_url}#reisebilder",
            )
            self.assertEqual(self.vacation.photos.get(is_cover=True).pk, item.pk)
            assert_cover(item.pk)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.vacation.photos.filter(pk=first.pk).update(is_cover=True)

        self.assertRedirects(
            self.client.post(self.detail_url, {"action": "remove-photo", "photo_id": third.pk}),
            f"{self.detail_url}#reisebilder",
        )
        self.assertFalse(self.vacation.photos.filter(is_cover=True).exists())
        assert_cover(first.pk)

    def test_cover_selection_requires_photo_from_current_owned_vacation(self):
        other_trip = Vacation.objects.create(source=self.vacation.source, first_line=1, last_line=1)
        photo = other_trip.photos.create(slot=1, image=b"photo", original_image=b"photo", checksum="b" * 64)
        action = {"action": "select-cover", "photo_id": photo.pk}

        self.login(self.owner)
        self.assertEqual(self.client.post(self.detail_url, action).status_code, 404)
        self.assertEqual(self.client.post(self.detail_url, action | {"photo_id": "bad"}).status_code, 400)
        self.login(self.other)
        other_url = reverse("vacations:detail", args=[other_trip.pk])
        self.assertEqual(self.client.post(other_url, action).status_code, 404)
        photo.refresh_from_db()
        self.assertFalse(photo.is_cover)

    def test_upload_rejects_wrong_format_size_or_more_than_three(self):
        self.login(self.owner)
        invalid = SimpleUploadedFile("fake.png", b"<svg></svg>", content_type="image/png")
        response = self.upload(invalid)
        self.assertContains(response, "lesbare JPEG")
        self.assertContains(response, 'data-default-panel="reisebilder"')
        with patch("core.images.MAX_UPLOAD_BYTES", 1):
            self.assertContains(self.upload(image_upload("red")), "höchstens 12 MB")
        with patch("core.images.MAX_PIXELS", 8):
            self.assertContains(self.upload(image_upload("red")), "höchstens 50 Megapixel")
        self.assertEqual(self.vacation.photos.count(), 0)
        for color, image_format in [("red", "PNG"), ("blue", "JPEG"), ("green", "WEBP")]:
            self.assertEqual(self.upload(image_upload(color, image_format)).status_code, 302)
        self.assertContains(self.upload(image_upload("yellow")), "bereits drei Bilder")
        self.assertEqual(list(self.vacation.photos.values_list("slot", flat=True)), [1, 2, 3])
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.vacation.photos.create(slot=4, image=b"test", checksum="b" * 64)

    def test_manual_stops_validate_coordinates_and_render_without_tracks(self):
        self.login(self.owner)
        self.assertContains(self.client.get(self.detail_url), 'id="vacation-map-pick"')
        data = {"action": "add-stop", "name": "Ort <A>", "latitude": 48.1234, "longitude": 11.4321}
        response = self.client.post(self.detail_url, data | {"latitude": 91})
        self.assertContains(response, "kleiner oder gleich")
        self.assertContains(response, 'data-default-panel="reiseorte"')
        self.assertFalse(self.vacation.stops.exists())
        self.assertRedirects(self.client.post(self.detail_url, data), f"{self.detail_url}#reiseorte")
        self.assertRedirects(
            self.client.post(self.detail_url, data | {"name": "Ort B", "latitude": 37.2, "longitude": 15.1}),
            f"{self.detail_url}#reiseorte",
        )
        response = self.client.get(self.detail_url)
        self.assertContains(response, "Ort &lt;A&gt;")
        self.assertContains(response, 'id="vacation-map-tiles" data-map-background')
        self.assertContains(response, 'id="vacation-map-search-query"')
        self.assertIn("https://photon.komoot.io", response.headers["Content-Security-Policy"])
        self.assertContains(response, "Standardmäßig ist die OpenStreetMap-Karte eingeschaltet")
        self.assertContains(response, "vendor/leaflet/leaflet.js")
        self.assertIn("https://tile.openstreetmap.org", response.headers["Content-Security-Policy"])
        self.assertEqual(self.markers(response), [
            {"label": "Ort <A>", "point": [48.1234, 11.4321], "inferred": False},
            {"label": "Ort B", "point": [37.2, 15.1], "inferred": False},
        ])
        self.assertContains(
            self.client.get(reverse("vacations:review", args=[self.vacation.pk])), self.detail_url,
        )
        remove = {"action": "remove-stop", "stop_id": self.vacation.stops.first().pk}
        self.login(self.other)
        self.assertEqual(self.client.post(self.detail_url, remove).status_code, 404)
        self.login(self.owner)
        self.assertRedirects(self.client.post(self.detail_url, remove), f"{self.detail_url}#reiseorte")
        self.assertEqual(self.vacation.stops.get().name, "Ort B")

    @skipUnless(apps.is_installed("tracks"), "Tracks sind in diesem Lauf deaktiviert.")
    def test_linked_track_endpoints_show_separate_areas_with_provenance(self):
        from tracks.models import Track, TrackVacationAssignment

        def link(owner, title, segments, automatic=False):
            point_count = sum(len(segment) for segment in segments)
            track = Track.objects.create(
                owner=owner, source_id=title, title=title, original_gpx=b"", source_sha256="b" * 64,
                started_at=datetime(2023, 5, 1, tzinfo=timezone.utc),
                point_count=point_count, valid_point_count=point_count, distance_m=1, segments=segments,
                quality_issues={"position_jump": {"count": 1}} if automatic else {}, analysis_version=1,
            )
            TrackVacationAssignment.objects.create(track=track, vacation=self.vacation, automatic=automatic)
            return track

        link(self.owner.user, "Rundfahrt", [
            [[48.0, 11.0], [47.0, 10.0]], [[46.0, 9.0], [45.0, 8.0]],
        ], automatic=True)
        link(self.owner.user, "Spaziergang", [[[45.01, 8.01], [45.02, 8.02]]])
        link(self.owner.user, "Anreise", [[[49.67, 9.74], [45.0, 8.0]]])
        without_location = link(self.owner.user, "Track ohne Koordinaten", [])
        link(self.other.user, "Fremder Track", [[[1.0, 1.0], [2.0, 2.0]]])
        self.login(self.owner)
        response = self.client.get(self.detail_url)
        self.assertEqual([marker["point"] for marker in self.markers(response)], [[48.0, 11.0], [45.0, 8.0]])
        self.assertTrue(all(marker["inferred"] for marker in self.markers(response)))
        self.assertContains(response, "Spaziergang")
        self.assertContains(response, "Automatisch zugeordnet")
        self.assertContains(response, "Automatisch nach Datum zugeordnet")
        self.assertContains(response, "Manuell zugeordnet")
        self.assertContains(response, "01.05.2023")
        self.assertContains(response, f'href="{reverse("tracks:detail", args=[without_location.pk])}"', count=1)
        self.assertContains(response, "GPS-Prüfhinweis")
        self.assertNotContains(response, "Fremder Track")

    @skipUnless(apps.is_installed("timeline"), "Zeitachse ist in diesem Lauf deaktiviert.")
    def test_timeline_only_maps_owner_within_known_vacation_period_and_bounds_payload(self):
        from timeline.models import TimelinePoint, TimelineRecord

        start, end = date(2026, 9, 3), date(2026, 9, 5)
        day_before = date(2026, 9, 2)

        def timeline_record(owner, kind, digest, first, last, coordinates):
            began = datetime.combine(first, time(10), tzinfo=timezone.utc)
            ended = datetime.combine(last, time(16), tzinfo=timezone.utc)
            record = TimelineRecord.objects.create(
                owner=owner, sha256=digest * 64, kind=kind, payload={},
                local_start=first, local_end=last, started_at=began, ended_at=ended,
            )
            TimelinePoint.objects.bulk_create([
                TimelinePoint(record=record, ordinal=index, latitude=latitude, longitude=longitude, observed_at=began)
                for index, (latitude, longitude) in enumerate(coordinates)
            ])
            return record

        visit = timeline_record(self.owner.user, "visit", "1", day_before, start, [(10, 11)])
        path = timeline_record(self.owner.user, "timelinePath", "2", start, end, [(20, 21), (22, 23), (24, 25)])
        activity = timeline_record(self.owner.user, "activity", "3", start, end, [(30, 31), (32, 33)])
        boundary = timeline_record(self.owner.user, "timelinePath", "4", day_before, start, [(40, 41), (42, 43)])
        private_other = timeline_record(self.other.user, "visit", "5", start, end, [(50, 51)])
        outside = timeline_record(self.owner.user, "visit", "6", day_before, day_before, [(60, 61)])
        after_map_limit = timeline_record(self.owner.user, "visit", "7", start, end, [(70, 71)])
        self.login(self.owner)
        self.assertEqual(self.markers(self.client.get(self.detail_url), "vacation-map-timeline"), [])
        self.vacation.start_date, self.vacation.end_date = start, end
        self.vacation.save(update_fields=["start_date", "end_date"])
        with (
            patch("vacations.places.TIMELINE_POINTS_PER_RECORD", 2),
            patch("vacations.places.TIMELINE_RECORDS_PER_KIND", 1),
        ):
            response = self.client.get(self.detail_url)
        self.assertContains(response, "Google-Maps-Zeitachse")
        self.assertContains(response, "Die Karte zeigt einen Ausschnitt")
        self.assertContains(response, "vor der Reise beginnen oder danach enden")
        self.assertContains(response, 'id="vacation-map-tiles" data-map-background')
        self.assertContains(response, 'id="vacation-map-search-query"')
        self.assertIn("https://photon.komoot.io", response.headers["Content-Security-Policy"])
        self.assertEqual(self.markers(response), [])
        by_url = {entry["url"]: entry for entry in self.markers(response, "vacation-map-timeline")}
        expected = {
            visit.pk: [[[10.0, 11.0]]],
            path.pk: [[[20.0, 21.0], [22.0, 23.0]]],
            activity.pk: [[[30.0, 31.0]], [[32.0, 33.0]]],
        }
        for pk, segments in expected.items():
            url = reverse("timeline:detail", args=[pk])
            self.assertContains(response, url)
            self.assertEqual(by_url[url]["segments"], segments)
        for omitted in (private_other, outside, boundary, after_map_limit):
            self.assertNotContains(response, reverse("timeline:detail", args=[omitted.pk]))
        self.assertEqual(path.points.count(), 3)

    @skipUnless(apps.is_installed("timeline"), "Zeitachse ist in diesem Lauf deaktiviert.")
    def test_timeline_map_hides_journey_from_and_back_home(self):
        from timeline.models import TimelinePoint, TimelineRecord

        home, apartment = (49.67, 9.74), (45.44, 12.33)

        def at(day, hour, minute=0):
            return datetime(2026, 7, day, hour, minute, tzinfo=timezone.utc)

        def record(kind, digest, began, ended, points):
            item = TimelineRecord.objects.create(
                owner=self.owner.user, sha256=digest * 64, kind=kind, payload={},
                local_start=began.date(), local_end=ended.date(), started_at=began, ended_at=ended,
            )
            TimelinePoint.objects.bulk_create([
                TimelinePoint(record=item, ordinal=index, latitude=lat, longitude=lon, observed_at=seen)
                for index, ((lat, lon), seen) in enumerate(points)
            ])
            return item

        self.vacation.start_date, self.vacation.end_date = date(2026, 7, 1), date(2026, 7, 10)
        self.vacation.save(update_fields=["start_date", "end_date"])
        hidden = [
            record("visit", "a", at(1, 0), at(1, 8), [(home, at(1, 0))]),
            record("timelinePath", "b", at(1, 8), at(1, 12), [(home, at(1, 8)), ((47.5, 11.0), at(1, 11))]),
            record("visit", "c", at(1, 11), at(1, 11, 30), [((47.5, 11.0), at(1, 11))]),
            record("activity", "d", at(1, 8), at(1, 15), [(home, at(1, 8)), (apartment, at(1, 15))]),
            record("timelinePath", "e", at(10, 9), at(10, 16), [(apartment, at(10, 9)), (home, at(10, 16))]),
            record("visit", "f", at(10, 16), at(10, 23), [(home, at(10, 16))]),
        ]
        arrival = record("visit", "g", at(1, 15), at(2, 9), [(apartment, at(1, 15))])
        local = record("timelinePath", "h", at(2, 10), at(2, 12), [(apartment, at(2, 10)), ((45.43, 12.34), at(2, 11))])
        approach = record("timelinePath", "i", at(1, 13), at(1, 16), [((46.0, 12.0), at(1, 13)), (apartment, at(1, 16))])
        departure = record("visit", "j", at(9, 18), at(10, 9), [(apartment, at(9, 18))])
        self.login(self.owner)
        response = self.client.get(self.detail_url)
        self.assertContains(response, "An- und Abreise ab Großrinderfeld sind ausgeblendet")
        by_url = {entry["url"]: entry for entry in self.markers(response, "vacation-map-timeline")}
        expected = {
            arrival.pk: [[[45.44, 12.33]]],
            local.pk: [[[45.44, 12.33], [45.43, 12.34]]],
            approach.pk: [[[45.44, 12.33]]],
            departure.pk: [[[45.44, 12.33]]],
        }
        self.assertEqual(set(by_url), {reverse("timeline:detail", args=[pk]) for pk in expected})
        for pk, segments in expected.items():
            self.assertEqual(by_url[reverse("timeline:detail", args=[pk])]["segments"], segments)
        for item in hidden:
            self.assertNotIn(reverse("timeline:detail", args=[item.pk]), by_url)

        journey = self.client.get(reverse("vacations:journey", args=[self.vacation.pk]))
        self.assertEqual(journey.status_code, 200)
        journey_by_url = {entry["url"]: entry for entry in journey.json()["timeline"]}
        for record, coordinates in (
            (hidden[1], [list(home), [47.5, 11.0]]),
            (hidden[4], [list(apartment), list(home)]),
        ):
            url = reverse("timeline:detail", args=[record.pk])
            self.assertEqual(journey_by_url[url]["segments"], [coordinates])
        for record in (local, arrival, departure):
            self.assertNotIn(reverse("timeline:detail", args=[record.pk]), journey_by_url)

    @skipUnless(apps.is_installed("timeline"), "Zeitachse ist in diesem Lauf deaktiviert.")
    def test_timeline_map_without_long_stay_leaves_out_records_near_home(self):
        from timeline.models import TimelinePoint, TimelineRecord

        day = date(2026, 8, 1)
        began = datetime(2026, 8, 1, 9, tzinfo=timezone.utc)
        records = {}
        for digest, coordinates in (("k", [(49.66, 9.73), (48.0, 10.0)]), ("l", [(45.0, 12.0), (45.1, 12.1)])):
            records[digest] = TimelineRecord.objects.create(
                owner=self.owner.user, sha256=digest * 64, kind="timelinePath", payload={},
                local_start=day, local_end=day, started_at=began, ended_at=began,
            )
            TimelinePoint.objects.bulk_create([
                TimelinePoint(record=records[digest], ordinal=index, latitude=lat, longitude=lon)
                for index, (lat, lon) in enumerate(coordinates)
            ])
        self.vacation.start_date = self.vacation.end_date = day
        self.vacation.save(update_fields=["start_date", "end_date"])
        self.login(self.owner)
        response = self.client.get(self.detail_url)
        self.assertNotContains(response, "sind ausgeblendet")
        self.assertContains(response, 'id="vacation-map-journey"')
        extra = self.client.get(reverse("vacations:journey", args=[self.vacation.pk])).json()
        self.assertEqual([item["url"] for item in extra["timeline"]], [
            reverse("timeline:detail", args=[records["k"].pk]),
        ])
        urls = [entry["url"] for entry in self.markers(response, "vacation-map-timeline")]
        self.assertEqual(urls, [reverse("timeline:detail", args=[records["l"].pk])])

    def markers(self, response, script_id="vacation-map-places"):
        return json.loads(re.search(
            rf'<script id="{script_id}" type="application/json">(.*?)</script>',
            response.content.decode(),
        ).group(1))
