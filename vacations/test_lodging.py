from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest import SkipTest
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account

if not apps.is_installed("vacations"):
    raise SkipTest("Urlaubshistorie ist in diesem Lauf deaktiviert.")

from .models import Accommodation, LodgingInvoice, Stay, Vacation, VacationSource
from .test_detail import image_upload


class LodgingTests(TestCase):
    def setUp(self):
        self.owner = Account.objects.create(user=get_user_model().objects.create_user("owner"))
        self.other = Account.objects.create(user=get_user_model().objects.create_user("other"))
        source = VacationSource.objects.create(owner=self.owner.user, checksum="test")
        self.trip = Vacation.objects.create(source=source, first_line=1, last_line=1, hotel="Alte Mühle")
        self.login(self.owner)
        self.link = reverse("vacations:link", args=[self.trip.pk])
        self.client.post(self.link, {"name": self.trip.hotel, "location": "Bremen"})
        self.stay = Stay.objects.get()
        self.url = reverse("vacations:invoice", args=[self.stay.pk])
        self.data = {
            "arrival": "2025-01-01", "departure": "2025-01-03", "total": "214,00",
            "currency": "eur", "lodging_amount": "200,00",
            "items-TOTAL_FORMS": "1", "items-INITIAL_FORMS": "0",
            "items-0-description": "Gästebeitrag", "items-0-amount": "14,00",
            "items-0-quantity": "4", "items-0-unit": "person_night", "items-0-category": "tax",
        }

    def login(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def test_house_directory_profile_assignment_and_safe_delete(self):
        create = reverse("vacations:accommodation_new")
        self.assertNotContains(self.client.get(create), "DatabaseDefault")
        directory = reverse("vacations:accommodations")
        self.assertEqual(self.client.post(create, {"name": "Haus am Hafen", "location": "Lindau"}).status_code, 302)
        house = Accommodation.objects.get(name="Haus am Hafen")
        profile = reverse("vacations:accommodation", args=[house.pk])
        edit = reverse("vacations:accommodation_edit", args=[house.pk])
        assign = reverse("vacations:accommodation_assign", args=[house.pk])
        delete = reverse("vacations:accommodation_delete", args=[house.pk])
        self.assertContains(self.client.get(directory, {"suche": "Lindau"}), "Haus am Hafen")
        self.assertNotContains(self.client.get(directory, {"suche": "Lindau"}), self.stay.accommodation.name)
        self.assertRedirects(self.client.post(edit, {"name": "Hafenhaus", "location": "Lindau"}), profile)
        self.assertEqual(self.client.post(create, {"name": "Hafenhaus", "location": "Lindau"}).status_code, 200)

        self.assertEqual(self.client.post(assign, {"vacation": self.trip.pk, "apartment": "Zimmer 3"}).status_code, 302)
        stay = house.stays.get()
        lodging = reverse("vacations:stay", args=[stay.pk])
        self.assertContains(self.client.get(profile + f"?aufenthalt={stay.pk}"), lodging)
        self.assertRedirects(self.client.post(
            reverse("vacations:stay_edit", args=[stay.pk]), {"apartment": "Zimmer 6"},
        ), lodging)
        stay.refresh_from_db()
        self.assertEqual(stay.apartment, "Zimmer 6")
        self.assertRedirects(self.client.post(delete), profile)
        self.assertTrue(Accommodation.objects.filter(pk=house.pk).exists())
        self.login(self.other)
        self.assertNotContains(self.client.get(directory), "Hafenhaus")
        self.assertEqual(self.client.get(profile).status_code, 404)
        self.assertEqual(self.client.post(assign, {"vacation": self.trip.pk}).status_code, 404)
        self.assertEqual(self.client.post(delete).status_code, 404)
        self.login(self.owner)
        self.client.post(lodging)
        self.assertRedirects(self.client.post(delete), directory)
        self.assertFalse(Accommodation.objects.filter(pk=house.pk).exists())

    def test_stay_map_uses_owned_local_track_segments(self):
        if not apps.is_installed("tracks"):
            self.skipTest("Tracks deaktiviert")
        from tracks.models import Track, TrackVacationAssignment

        house = self.stay.accommodation
        house.latitude, house.longitude = Decimal("49"), Decimal("9")
        house.save(update_fields=["latitude", "longitude"])
        local = [[[49, 9], [49.01, 9]], [[49.02, 9], [49.03, 9]]]
        for index, (owner, geometry) in enumerate((
            (self.owner.user, local),
            (self.other.user, local),
            (self.owner.user, [[[49, 9], [47, 11]]]),
        )):
            track = Track.objects.create(
                owner=owner, source_id=str(index), source_sha256="b" * 64, original_gpx=b"",
                title=f"Tour {index}", segments=geometry, distance_m=1200,
                quality_issues={}, point_count=4, valid_point_count=4, analysis_version=1,
            )
            TrackVacationAssignment.objects.create(track=track, vacation=self.trip)
        response = self.client.get(reverse("vacations:stay", args=[self.stay.pk]))
        data = response.context["map_data"]
        self.assertEqual(data["point"], [49, 9])
        self.assertEqual([(tour["title"], tour["segments"]) for tour in data["tours"]], [("Tour 0", local)])
        if apps.is_installed("timeline"):
            self.assertContains(response, "An- und Abreise")

    def test_health_tours_private_bounded_and_reconciled(self):
        if not (apps.is_installed("health") and apps.is_installed("tracks")):
            self.skipTest("Google Health und Tracks erforderlich")
        from core.week_intervals import Interval
        from tracks.models import Track, TrackVacationAssignment

        self.trip.start_date, self.trip.end_date = date(2026, 9, 1), date(2026, 9, 19)
        self.trip.save(update_fields=["start_date", "end_date"])
        begin = datetime(2026, 9, 3, 10, tzinfo=timezone.utc)
        end = begin + timedelta(minutes=20)
        geometry = [(49, 9), (49.004, 9), (49.01, 9)]
        track = Track.objects.create(
            owner=self.owner.user, source_id="linked", source_sha256="b" * 64, original_gpx=b"",
            title="Importierter Waldweg", segments=[geometry], distance_m=1112, started_at=begin, ended_at=end,
            quality_issues={}, point_count=3, valid_point_count=3, analysis_version=1,
        )
        TrackVacationAssignment.objects.create(track=track, vacation=self.trip)
        activity = Interval(
            int(begin.timestamp() * 1000), int(end.timestamp() * 1000), 1112, "hike", "health_gps",
            tuple(geometry), "health:1",
        )
        url = reverse("vacations:stay_tours", args=[self.stay.pk])
        shell_url = reverse("vacations:stay", args=[self.stay.pk])
        with patch("core.week_health.health_intervals", side_effect=[([activity], False), ([], False), ([], False)]) as archive:
            shell = self.client.get(shell_url)
            self.assertContains(shell, "Importierter Waldweg")
            self.assertNotContains(shell, "Wanderung · 03.09.2026")
            archive.assert_not_called()
            response = self.client.get(url)
            self.assertEqual(archive.call_count, 3)
            archive.assert_any_call(self.owner.user, date(2026, 9, 1), date(2026, 9, 7))
            archive.assert_called_with(self.owner.user, date(2026, 9, 15), date(2026, 9, 19))
            self.assertIn("no-store", response["Cache-Control"])
            self.assertEqual(response["Content-Type"], "application/json")
            self.assertNotIn("more_url", response.json())
            self.assertEqual([tour["title"] for tour in response.json()["tours"]], ["Wanderung · 03.09.2026"])
            self.assertAlmostEqual(response.json()["distance"], 1.112)
            self.login(self.other)
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_lodging_dates_and_markers_disambiguate_multiple_stays(self):
        if not apps.is_installed("health"):
            self.skipTest("Google Health erforderlich")
        from core.week_intervals import Interval

        self.trip.start_date, self.trip.end_date = date(2026, 9, 1), date(2026, 9, 8)
        self.trip.save(update_fields=["start_date", "end_date"])
        other_house = Accommodation.objects.create(owner=self.owner.user, name="Andere Unterkunft", latitude=48, longitude=9)
        self.trip.stays.create(accommodation=other_house)
        stay_url = reverse("vacations:stay", args=[self.stay.pk])
        self.assertContains(self.client.get(stay_url), "Buchungszeitraum offen")
        endpoint = reverse("vacations:stay_tours", args=[self.stay.pk])
        begin = datetime(2026, 9, 5, 10, tzinfo=timezone.utc)
        items = [
            Interval(int(begin.timestamp() * 1000), int((begin + timedelta(minutes=15)).timestamp() * 1000),
                     800, "walk", "health_gps", ((lat, 9), (lat + .007, 9)), f"health:{lat}")
            for lat in (49, 48)
        ]
        with patch("core.week_health.health_intervals", return_value=(items, False)) as archive:
            self.assertEqual(self.client.get(endpoint).json()["tours"], [])
            archive.assert_not_called()
            house = self.stay.accommodation
            house.latitude, house.longitude = 49, 9
            house.save(update_fields=["latitude", "longitude"])
            available = self.client.get(endpoint).json()
            self.assertEqual(len(available["tours"]), 1)
            self.assertEqual(available["tours"][0]["segments"][0][0], [49, 9])
            self.assertTrue(available["limited"])
            LodgingInvoice.objects.create(
                stay=self.stay, arrival=date(2026, 9, 4), departure=date(2026, 9, 6), total=100,
                scan=b"test", filename="test.pdf", checksum="fake", currency="EUR",
            )
            archive.reset_mock()
            self.assertEqual(self.client.get(stay_url).context["nights"], 2)
            self.client.get(endpoint)
            archive.assert_called_once_with(self.owner.user, date(2026, 9, 4), date(2026, 9, 6))

    def test_accommodation_coordinates_are_reused_without_overwriting_trip_stops(self):
        accommodation = self.stay.accommodation
        url = reverse("vacations:accommodation_map", args=[self.stay.pk])
        detail = reverse("vacations:detail", args=[self.trip.pk])
        overview = reverse("vacations:overview")
        stop = self.trip.stops.create(name="Reiseort", latitude=50, longitude=8)
        other_trip = Vacation.objects.create(source=self.trip.source, first_line=2, last_line=2)
        self.trip.stays.create(accommodation=accommodation, apartment="Oben")
        original = self.client.get(overview).context["world_map"].revision
        page = self.client.get(url)
        self.assertContains(page, "Karte zur Ortsauswahl")
        self.assertContains(page, "Ort auf der Karte suchen")
        self.assertIn("https://photon.komoot.io", page["Content-Security-Policy"])
        self.assertContains(self.client.post(url, {"latitude": "0"}), "beide Koordinaten")
        self.assertEqual(self.client.post(url, {"latitude": "-91", "longitude": "9"}).status_code, 200)
        accommodation.refresh_from_db()
        self.assertIsNone(accommodation.latitude)
        self.assertRedirects(
            self.client.post(url, {"latitude": "0", "longitude": "8.5"}),
            reverse("vacations:stay", args=[self.stay.pk]),
        )
        accommodation.refresh_from_db()
        self.assertEqual((accommodation.latitude, accommodation.longitude), (Decimal(0), Decimal("8.5")))
        markers = self.client.get(detail).context["markers"]
        self.assertEqual([marker["point"] for marker in markers], [[50.0, 8.0], [0.0, 8.5]])
        self.assertTrue(markers[-1]["base"])
        self.assertEqual(self.client.get(overview).context["world_map"].revision, original)
        other_trip.stays.create(accommodation=accommodation)
        self.assertContains(self.client.get(reverse("vacations:detail", args=[other_trip.pk])), "Basislager:")
        world_map = self.client.get(overview).context["world_map"]
        self.assertEqual(world_map.manual_count, 2)
        self.assertNotEqual(world_map.revision, original)

        second = Accommodation.objects.create(name="Andere Unterkunft", owner=self.owner.user)
        self.trip.stays.create(accommodation=second)
        self.assertIsNone(self.client.get(detail).context["base"])
        self.assertEqual(self.client.get(overview).context["world_map"].manual_count, 2)

        self.login(self.other)
        self.assertEqual(self.client.post(url, {"latitude": "10", "longitude": "9"}).status_code, 404)
        self.login(self.owner)
        self.assertEqual(self.client.post(url, {"latitude": "", "longitude": ""}).status_code, 302)
        self.assertEqual(self.client.get(overview).context["world_map"].revision, original)
        self.assertEqual(self.trip.stops.get(), stop)

    def test_accommodation_profile(self):
        profile = reverse("vacations:accommodation_profile", args=[self.stay.pk])
        photo = reverse("vacations:accommodation_photo", args=[self.stay.pk])
        self.assertEqual(self.client.get(photo).status_code, 404)
        data = {"contact": "Erika", "website": "https://example.org", "email": "info@example.org",
                "phone": "+43 123 456", "whatsapp": "0043 123 456", "notes": "Zimmer oben"}
        response = self.client.post(profile, {**data, "photo": image_upload("blue")}, follow=True)
        for text in ["Erika", "https://example.org", "mailto:", "tel:+43123456",
                     "https://wa.me/43123456", "Zimmer oben", photo]:
            self.assertContains(response, text)
        self.assertContains(self.client.get(reverse("vacations:detail", args=[self.trip.pk])), photo)
        viewed = self.client.get(photo)
        self.assertIn("no-store", viewed["Cache-Control"])
        raw = b"".join(viewed.streaming_content)
        self.assertTrue(raw.startswith(b"\xff\xd8"))
        self.assertNotIn(b"Private EXIF", raw)
        reopened = self.client.get(profile)
        self.assertFalse(reopened.context["form"].is_bound)
        self.assertContains(reopened, 'value="Erika"')
        self.assertContains(reopened, 'value="+43123456"')
        self.assertEqual(self.client.post(profile, {**data, "notes": "Neu"}).status_code, 302)
        self.assertEqual(b"".join(self.client.get(photo).streaming_content), raw)
        for invalid in [{"website": "ftp://example.org"}, {"whatsapp": "123"},
                        {"photo": SimpleUploadedFile("bad.jpg", b"invalid")}]:
            self.assertEqual(self.client.post(profile, invalid).status_code, 200)
        self.login(self.other)
        self.assertEqual(self.client.get(profile).status_code, 404)
        self.assertEqual(self.client.post(profile, {"remove_photo": "on"}).status_code, 404)
        self.assertEqual(self.client.get(photo).status_code, 404)
        self.login(self.owner)
        self.assertContains(self.client.get(profile), "Neu")
        response = self.client.post(profile, {**data, "remove_photo": "on"}, follow=True)
        self.assertContains(response, "Erika")
        self.assertContains(response, "https://wa.me/43123456")
        self.assertEqual(self.client.get(photo).status_code, 404)

    def test_pdf_preview(self):
        raw = b"%PDF-1.4\n%%EOF"
        self.client.post(self.url, {**self.data, "original": SimpleUploadedFile("bill.pdf", raw)})
        bill = LodgingInvoice.objects.get()
        scan = reverse("vacations:scan", args=[bill.pk])
        url = scan + "?view=pdf"
        page = self.client.get(reverse("vacations:stay", args=[self.stay.pk]))
        self.assertContains(page, f'href="{url}"')
        self.assertContains(page, "PDF anzeigen")
        preview = self.client.get(url)
        self.assertEqual(preview["Content-Type"], "application/pdf")
        self.assertIn("inline", preview["Content-Disposition"])
        self.assertIn("no-store", preview["Cache-Control"])
        self.assertEqual(b"".join(preview.streaming_content), raw)
        self.assertIn("attachment", self.client.get(scan)["Content-Disposition"])
        self.login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_roundtrip(self):
        create = self.client.get(self.url)
        self.assertFalse(create.context["form"].is_bound)
        self.assertContains(create, 'value="EUR"')
        self.assertContains(self.client.get(self.link), "Alte Mühle")
        self.client.post(self.link, {"existing": self.stay.accommodation_id})
        self.assertEqual(Stay.objects.count(), 1)
        upload = image_upload("blue")
        raw = upload.read()
        upload.seek(0)
        response = self.client.post(self.url, {
            **self.data, "original": upload, "transcription": SimpleUploadedFile("ocr.txt", b"Scan <text>"),
        }, follow=True)
        self.assertContains(response, "Scan &lt;text&gt;")
        self.assertContains(response, "100,00 EUR pro Nacht")
        self.assertContains(response, "3,50 EUR pro Person und Nacht")
        self.assertContains(response, "Gästebeitrag")
        bill = LodgingInvoice.objects.get()
        scan = reverse("vacations:scan", args=[bill.pk])
        self.assertIn("attachment", self.client.get(scan + "?view=pdf")["Content-Disposition"])
        download = self.client.get(scan)
        self.assertEqual(b"".join(download.streaming_content), raw)
        self.assertIn("attachment", download["Content-Disposition"])
        self.assertIn("no-store", download["Cache-Control"])
        duplicate = self.client.post(self.url, {**self.data, "original": image_upload("blue")})
        self.assertContains(duplicate, "bereits gespeichert")
        edit = reverse("vacations:edit_invoice", args=[self.stay.pk, bill.pk])
        self.assertContains(self.client.get(edit), "Scan &lt;text&gt;")
        response = self.client.post(edit, {
            **self.data, "items-INITIAL_FORMS": "1", "items-0-id": bill.items.get().pk,
            "items-0-amount": "16", "text": "Korrektur",
        }, follow=True)
        self.assertContains(response, "4,00 EUR pro Person und Nacht")
        self.assertContains(response, "Korrektur")
        self.assertEqual(bytes(LodgingInvoice.objects.get().scan), raw)
        self.login(self.other)
        for url in (self.link, self.url, edit, scan, reverse("vacations:stay", args=[self.stay.pk])):
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_invalid_inputs_do_not_save(self):
        foreign = Accommodation.objects.create(name="Fremd", owner=self.other.user)
        self.assertEqual(self.client.post(self.link, {"existing": foreign.pk}).status_code, 200)
        self.assertEqual(Stay.objects.count(), 1)
        for invalid in (
            {"original": SimpleUploadedFile("fake.pdf", b"invalid")},
            {"items-0-quantity": "0"}, {"lodging_amount": "250"}, {"departure": "2024-01-01"},
        ):
            response = self.client.post(self.url, {**self.data, "original": image_upload("blue"), **invalid})
            self.assertEqual(response.status_code, 200)
            self.assertFalse(LodgingInvoice.objects.exists())
