from decimal import Decimal
from unittest import SkipTest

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
