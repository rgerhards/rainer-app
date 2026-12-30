import base64
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from core.tests.profiles import full_account

from .models import Receipt, ReceiptScan, ReceiptScanPage
from .scan_inbox import (
    MAX_MOBILE_PAGE_BYTES,
    MAX_STORED_PAGE_BYTES,
    discard_scan,
    display_jpeg,
    prepare_scan_upload,
    store_scan,
)

if apps.is_installed("lunch"):
    from lunch.mobile import _digest
    from lunch.models import MobileDevice


def image_bytes(colour, size=(120, 80), *, format="JPEG", **options):
    output = BytesIO()
    Image.new("RGB", size, colour).save(output, format, **options)
    return output.getvalue()


def uploaded_image(colour="white", **options):
    return SimpleUploadedFile("beleg.jpg", image_bytes(colour, **options))


class ReceiptScanStorageTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="scan-storage")
        self.other = get_user_model().objects.create_user(username="scan-storage-other")

    def test_prepares_exif_orientation_and_removes_metadata(self):
        exif = Image.Exif()
        exif[274] = 6
        exif[270] = "strip this"
        raw = image_bytes("white", exif=exif, icc_profile=b"strip this too")
        pages = prepare_scan_upload([SimpleUploadedFile("beleg.jpg", raw), uploaded_image("black", format="PNG")])
        self.assertEqual(pages[0].source_digest, sha256(raw).digest())
        scan, created = store_scan(self.owner.pk, uuid4(), pages)
        self.assertTrue(created)
        self.assertEqual(scan.page_count, 2)
        first, second = scan.pages.all()
        self.assertEqual((first.position, first.width, first.height), (1, 80, 120))
        with Image.open(BytesIO(bytes(first.image))) as stored:
            self.assertEqual((stored.format, stored.size), ("AVIF", (80, 120)))
            self.assertFalse(stored.getexif())
            self.assertNotIn("icc_profile", stored.info)
        self.assertEqual((second.position, second.width, second.height), (2, 120, 80))

    def test_jpeg_fallback_when_avif_is_unavailable(self):
        with patch("purchases.scan_inbox.features.check_module", return_value=False):
            page, = prepare_scan_upload([uploaded_image()])
        with Image.open(BytesIO(page.image)) as stored:
            self.assertEqual((stored.format, stored.mode), ("JPEG", "L"))
        self.assertEqual(display_jpeg(memoryview(page.image)), page.image)

    def test_jpeg_fallback_when_avif_exceeds_storage_limit(self):
        save = Image.Image.save

        def oversize_avif(image, output, format, **options):
            if format == "AVIF":
                output.write(b"\0" * (MAX_STORED_PAGE_BYTES + 1))
            else:
                save(image, output, format, **options)

        with patch.object(Image.Image, "save", oversize_avif):
            page, = prepare_scan_upload([uploaded_image()])
        with Image.open(BytesIO(page.image)) as stored:
            self.assertEqual(stored.format, "JPEG")
        self.assertLessEqual(len(page.image), MAX_STORED_PAGE_BYTES)

    def test_rejects_bad_pages_before_storing_anything(self):
        inputs = [
            [],
            [uploaded_image()] * 7,
            [uploaded_image(), SimpleUploadedFile("fake.jpg", b"not an image")],
            [SimpleUploadedFile("large.jpg", b"\x00" * (5 * 1024 * 1024 + 1))],
        ]
        for files in inputs:
            with self.subTest(count=len(files)), self.assertRaises(ValidationError):
                prepare_scan_upload(files)
        with patch("purchases.scan_inbox.MAX_INPUT_PIXELS", 1), self.assertRaises(ValidationError):
            prepare_scan_upload([uploaded_image()])
        self.assertFalse(ReceiptScan.objects.exists())

    def test_discard_removes_pages_without_recreating_from_a_retry(self):
        prepared = prepare_scan_upload([uploaded_image()])
        scan, _ = store_scan(self.owner.pk, uuid4(), prepared)
        self.assertFalse(discard_scan(self.other.pk, scan.pk))
        self.assertTrue(discard_scan(self.owner.pk, scan.pk))
        retry, created = store_scan(self.owner.pk, scan.capture_id, prepared)
        self.assertFalse(created)
        self.assertEqual(retry.status, ReceiptScan.Status.DISCARDED)
        self.assertFalse(ReceiptScanPage.objects.exists())
        replacement, created = store_scan(self.owner.pk, uuid4(), prepared)
        self.assertTrue(created)
        self.assertNotEqual(replacement.pk, scan.pk)

    def test_existing_images_match_after_days_across_uuids_and_only_within_owner(self):
        prepared = prepare_scan_upload([uploaded_image()])
        scan, created = store_scan(self.owner.pk, uuid4(), prepared)
        self.assertTrue(created)
        ReceiptScan.objects.filter(pk=scan.pk).update(created_at=timezone.now() - timedelta(days=14))

        for status in (ReceiptScan.Status.PENDING, ReceiptScan.Status.COMPLETED):
            with self.subTest(status=status):
                ReceiptScan.objects.filter(pk=scan.pk).update(status=status)
                duplicate, created = store_scan(self.owner.pk, uuid4(), prepared)
                self.assertFalse(created)
                self.assertEqual((duplicate.pk, duplicate.status), (scan.pk, status))
                self.assertEqual(ReceiptScan.objects.filter(owner=self.owner).count(), 1)

        other, created = store_scan(self.other.pk, uuid4(), prepared)
        self.assertTrue(created)
        self.assertNotEqual(other.pk, scan.pk)

    def test_receipt_deletion_preserves_completed_scan_and_idempotency(self):
        prepared = prepare_scan_upload([uploaded_image()])
        scan, _ = store_scan(self.owner.pk, uuid4(), prepared)
        receipt = Receipt.objects.create(owner=self.owner, filename="receipt.pdf", pdf=b"", content_hash="sample")
        scan.status = ReceiptScan.Status.COMPLETED
        scan.receipt = receipt
        scan.save(update_fields=["status", "receipt"])
        receipt.delete()
        retry, created = store_scan(self.owner.pk, scan.capture_id, prepared)
        self.assertFalse(created)
        self.assertEqual(retry.status, ReceiptScan.Status.COMPLETED)
        self.assertIsNone(retry.receipt_id)
        self.assertEqual(retry.pages.count(), 1)
        self.assertFalse(discard_scan(self.owner.pk, scan.pk))


@skipUnless(apps.is_installed("lunch"), "paired mobile support requires the optional lunch app")
class ReceiptScanMobileTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for name, token in (("owner", "P" * 43), ("other", "Q" * 43)):
            user = get_user_model().objects.create_user(username=f"scan-mobile-{name}")
            account = full_account(user=user)
            MobileDevice.objects.create(
                account=account, account_epoch=account.epoch, token_digest=_digest("token", token),
                expires_at=timezone.now(), paired_at=timezone.now(),
            )
            setattr(cls, name, user)
            setattr(cls, f"{name}_headers", {"Authorization": f"Bearer {token}"})

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.url = reverse("purchases:mobile_scans")
        self.capture_id = str(uuid4())
        self.white = base64.b64encode(image_bytes("white")).decode("ascii")
        self.black = base64.b64encode(image_bytes("black")).decode("ascii")

    def post(self, pages, *, headers=None, capture_id=None):
        return self.client.post(
            self.url, {"capture_id": capture_id or self.capture_id, "pages": pages},
            content_type="application/json", secure=True, headers=self.owner_headers if headers is None else headers,
        )

    @override_settings(DATA_UPLOAD_MAX_MEMORY_SIZE=16)
    def test_upload_exact_retry_conflict_and_account_isolation(self):
        response = self.post([self.white, self.black])
        self.assertEqual(response.status_code, 200)
        scan = response.json()
        self.assertEqual(scan["status"], "pending")
        self.assertEqual(scan["page_count"], 2)
        self.assertEqual(self.post([self.white, self.black]).json(), scan)
        self.assertEqual(self.post([self.black, self.white]).status_code, 409)
        page_url = reverse("purchases:mobile_scan_page", args=(scan["id"], 2))
        page = self.client.get(page_url, secure=True, headers=self.owner_headers)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page["Content-Type"], "image/jpeg")
        self.assertLessEqual(len(page.content), MAX_MOBILE_PAGE_BYTES)
        self.assertEqual(page["X-Rainer-Private"], "1")
        self.assertIn("no-store", page["Cache-Control"])
        with Image.open(BytesIO(page.content)) as stored:
            self.assertEqual(stored.format, "JPEG")
            self.assertEqual(stored.getpixel((0, 0)), 0)
        self.assertEqual(self.client.get(page_url, secure=True, headers=self.other_headers).status_code, 404)
        self.assertEqual(self.client.get(self.url, secure=True, headers=self.other_headers).json()["scans"], [])
        other = self.post([self.black], headers=self.other_headers)
        self.assertEqual(other.status_code, 200)
        self.assertNotEqual(other.json()["id"], scan["id"])
        self.assertEqual(self.client.get(self.url, secure=True, headers=self.owner_headers).json()["scans"], [scan])

    def test_rejects_invalid_input_without_partial_scan(self):
        png = base64.b64encode(image_bytes("white", format="PNG")).decode("ascii")
        for pages in ([], self.white, [self.white] * 7, [None], ["@"], [self.white, png]):
            with self.subTest(input_type=type(pages), pages_count=len(pages)):
                self.assertEqual(self.post(pages).status_code, 400)
        self.assertEqual(self.post([self.white], capture_id="bad-id").status_code, 400)
        with patch("purchases.mobile_scans.MAX_JSON_BYTES", 8):
            self.assertEqual(self.post([self.white]).status_code, 400)
        with patch("purchases.mobile_scans.MAX_ENCODED_PAGE_BYTES", 8):
            self.assertEqual(self.post([self.white]).status_code, 400)
        self.assertFalse(ReceiptScan.objects.exists())

    def test_identical_upload_acknowledges_submitted_uuid_and_returns_existing_id(self):
        original = self.post([self.white]).json()
        second_uuid = str(uuid4())
        repeated = self.post([self.white], capture_id=second_uuid)
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.json(), {**original, "capture_id": second_uuid})
        self.assertEqual(ReceiptScan.objects.count(), 1)
        self.assertEqual(self.client.get(self.url, secure=True, headers=self.owner_headers).json()["scans"], [original])

    def test_requires_paired_device_and_active_purchases_module(self):
        self.assertEqual(self.post([self.white], headers={}).status_code, 401)
        self.assertEqual(self.client.get(self.url, secure=True).status_code, 401)
        account = self.owner.account
        account.module_keys = [key for key in account.module_keys if key != "purchases"]
        account.save(update_fields=["module_keys"])
        self.assertEqual(self.post([self.white]).status_code, 403)
        self.assertEqual(self.client.get(self.url, secure=True, headers=self.owner_headers).status_code, 403)
        self.assertFalse(ReceiptScan.objects.exists())

    def test_listing_paginates_and_excludes_discarded(self):
        first = self.post([self.white]).json()
        gray = base64.b64encode(image_bytes("gray")).decode("ascii")
        removed = self.post([gray], capture_id=str(uuid4())).json()
        self.assertTrue(discard_scan(self.owner.pk, removed["id"]))
        last = self.post([self.black], capture_id=str(uuid4())).json()
        with patch("purchases.mobile_scans.LIST_LIMIT", 1):
            current = self.client.get(self.url, secure=True, headers=self.owner_headers).json()
            self.assertEqual(current, {"scans": [last], "next_before": last["id"]})
            older = self.client.get(
                self.url, {"before": current["next_before"]}, secure=True, headers=self.owner_headers,
            )
            self.assertEqual(older.json(), {"scans": [first], "next_before": None})
        url = reverse("purchases:mobile_scan_page", args=(removed["id"], 1))
        self.assertEqual(self.client.get(url, secure=True, headers=self.owner_headers).status_code, 404)


class ReceiptScanUpgradeTests(TransactionTestCase):
    def test_additive_migration_keeps_an_existing_receipt(self):
        previous = [("purchases", "0014_restaurant_visit")]
        migration = [("purchases", "0015_receipt_scan")]
        latest = [("purchases", "0016_receipt_scan_duplicate_matching")]
        executor = MigrationExecutor(connection)
        self.addCleanup(self.restore_latest_migrations)
        executor.migrate(previous)
        previous_apps = executor.loader.project_state(previous).apps
        owner = get_user_model().objects.create_user(username="scan-upgrade")
        preexisting_receipt = previous_apps.get_model("purchases", "Receipt").objects.create(
            owner_id=owner.pk, filename="bestehend.pdf", pdf=b"original", content_hash="preexisting",
            comment="Bestehender Beleg",
        )
        executor = MigrationExecutor(connection)
        executor.migrate(migration)
        scan_model = executor.loader.project_state(migration).apps.get_model("purchases", "ReceiptScan")
        prepared = prepare_scan_upload([uploaded_image()])
        payload_digest = sha256(prepared[0].source_digest).hexdigest()
        preexisting_scan = scan_model.objects.create(
            owner_id=owner.pk, capture_id=uuid4(), page_count=1, payload_digest=payload_digest,
        )
        MigrationExecutor(connection).migrate(latest)
        receipt = Receipt.objects.get(pk=preexisting_receipt.pk)
        self.assertEqual(
            (receipt.owner_id, receipt.comment, bytes(receipt.pdf)), (owner.pk, "Bestehender Beleg", b"original"),
        )
        duplicate, created = store_scan(owner.pk, uuid4(), prepared)
        self.assertFalse(created)
        self.assertEqual((duplicate.pk, duplicate.transcription_digest), (preexisting_scan.pk, ""))
        scan, created = store_scan(owner.pk, uuid4(), prepare_scan_upload([uploaded_image("gray")]))
        self.assertTrue(created)
        self.assertEqual(scan.pages.count(), 1)

    @staticmethod
    def restore_latest_migrations():
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
