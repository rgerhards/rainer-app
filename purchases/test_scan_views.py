from datetime import date
from io import BytesIO
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse
from PIL import Image

from accounts.models import Account

from .models import Receipt, ReceiptScan
from .scan_inbox import prepare_scan_upload, store_scan


def _image_file(name, dimensions):
    with BytesIO() as raw:
        Image.new("RGB", dimensions, color="white").save(raw, "PNG")
        return SimpleUploadedFile(name, raw.getvalue(), content_type="image/png")


class ScanInboxViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = Account.objects.create(user=users.create_user("beleg"), module_keys=["purchases"])
        cls.other = Account.objects.create(user=users.create_user("anderer-beleg"), module_keys=["purchases"])
        cls.disabled = Account.objects.create(user=users.create_user("ohne-einkaeufe"), module_keys=[])

    def sign_in(self, account, client=None):
        client = client or self.client
        client.force_login(account.user)
        session = client.session
        session["account_epoch"] = account.epoch
        session.save()

    def setUp(self):
        self.sign_in(self.owner)
        self.inbox = reverse("purchases:scan_inbox")

    def make_scan(self, account):
        pages = prepare_scan_upload([_image_file("beleg.png", (18, 30))])
        scan, _ = store_scan(account.user_id, uuid4(), pages)
        return scan

    def test_receipt_photo_upload_preserves_page_order_and_can_be_retried(self):
        entry = self.client.get(reverse("purchases:overview"))
        self.assertContains(entry, f'href="{self.inbox}"')
        initial = self.client.get(self.inbox)
        capture_id = initial.context["form"]["capture_id"].value()

        def submission():
            return {"capture_id": capture_id, "seiten": [
                _image_file("zuerst.png", (18, 30)),
                _image_file("danach.png", (30, 18)),
            ]}

        uploaded = self.client.post(self.inbox, submission())
        scan = ReceiptScan.objects.get(owner=self.owner.user)
        detail = reverse("purchases:scan_detail", args=[scan.pk])
        self.assertRedirects(uploaded, detail)
        self.assertRedirects(self.client.post(self.inbox, submission()), detail)
        duplicate = self.client.post(self.inbox, {**submission(), "capture_id": uuid4()}, follow=True)
        self.assertRedirects(duplicate, detail)
        self.assertContains(duplicate, "Diese Belegfotos sind im Eingang bereits vorhanden.")
        self.assertEqual(ReceiptScan.objects.filter(owner=self.owner.user).count(), 1)
        self.assertEqual(list(scan.pages.values_list("position", "width", "height")), [(1, 18, 30), (2, 30, 18)])
        self.assertContains(self.client.get(self.inbox), "Offen · 2 Seiten")

        listing = self.client.get(detail)
        first = reverse("purchases:scan_page", args=[scan.pk, 1])
        second = reverse("purchases:scan_page", args=[scan.pk, 2])
        self.assertLess(listing.content.index(first.encode()), listing.content.index(second.encode()))
        for url, dimensions in [(first, (18, 30)), (second, (30, 18))]:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "image/jpeg")
            self.assertIn("no-store", response["Cache-Control"])
            self.assertEqual(response["X-Rainer-Private"], "1")
            with Image.open(BytesIO(b"".join(response.streaming_content))) as photo:
                self.assertEqual(photo.size, dimensions)

    def test_bad_image_rejects_the_whole_upload(self):
        response = self.client.post(self.inbox, {"capture_id": uuid4(), "seiten": [
            _image_file("beleg.png", (18, 30)),
            SimpleUploadedFile("defekt.jpg", b"unreadable", content_type="image/jpeg"),
        ]})
        self.assertContains(response, "kein lesbares Bild")
        self.assertFalse(ReceiptScan.objects.exists())

    def test_private_scan_cannot_be_accessed_or_discarded_by_other_accounts(self):
        scan = self.make_scan(self.other)
        urls = [
            reverse("purchases:scan_detail", args=[scan.pk]),
            reverse("purchases:scan_page", args=[scan.pk, 1]),
            reverse("purchases:scan_discard", args=[scan.pk]),
        ]
        self.assertNotContains(self.client.get(self.inbox), urls[0])
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(urls[-1]).status_code, 404)
        scan.refresh_from_db()
        self.assertEqual(scan.status, ReceiptScan.Status.PENDING)

        self.sign_in(self.disabled)
        self.assertEqual(self.client.get(self.inbox).status_code, 404)
        self.client.logout()
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 302)

    def test_pending_scan_discard_requires_confirmation_and_csrf(self):
        scan = self.make_scan(self.owner)
        discard = reverse("purchases:scan_discard", args=[scan.pk])
        detail = reverse("purchases:scan_detail", args=[scan.pk])
        page = reverse("purchases:scan_page", args=[scan.pk, 1])
        client = Client(enforce_csrf_checks=True)
        self.sign_in(self.owner, client)
        self.assertContains(client.get(discard), "Alle Fotos dieses Belegs werden endgültig gelöscht.")
        self.assertTrue(scan.pages.exists())
        self.assertEqual(client.post(discard).status_code, 403)
        self.assertRedirects(client.post(discard, {"csrfmiddlewaretoken": client.cookies["csrftoken"].value}), self.inbox)
        self.assertEqual(client.get(detail).status_code, 404)
        self.assertEqual(client.get(page).status_code, 404)
        self.assertFalse(scan.pages.exists())

    def test_processed_scan_and_receipt_link_both_ways_with_default_merchant_filter(self):
        scan = self.make_scan(self.owner)
        receipt = Receipt.objects.create(
            owner=self.owner.user, filename="EDEKA.jpg", has_pdf=False, pdf=b"", content_hash="b" * 64,
            merchant=Receipt.Merchant.EDEKA, purchase_date=date(2026, 12, 30), parse_source=Receipt.ParseSource.SCAN,
        )
        scan.status = ReceiptScan.Status.COMPLETED
        scan.receipt = receipt
        scan.save(update_fields=["status", "receipt"])
        detail = reverse("purchases:scan_detail", args=[scan.pk])
        receipt_detail = reverse("purchases:detail", args=[receipt.pk])
        self.assertContains(self.client.get(self.inbox), "Verarbeitet · 1 Seite")
        self.assertContains(self.client.get(detail), f'href="{receipt_detail}#beleg"')
        receipt_page = self.client.get(receipt_detail)
        self.assertEqual(receipt_page.context["selected"], receipt)
        self.assertContains(receipt_page, f'href="{detail}"')
        self.assertEqual(self.client.post(reverse("purchases:scan_discard", args=[scan.pk])).status_code, 404)

        receipt.delete()
        archived = self.client.get(detail)
        self.assertContains(archived, "Zu diesen Fotos ist kein ausgewerteter Kassenbon verfügbar.")
        self.assertContains(archived, "Foto der Belegseite 1")
