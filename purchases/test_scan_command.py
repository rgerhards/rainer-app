import base64
from io import BytesIO, StringIO, TextIOWrapper
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command, CommandError
from django.test import TestCase
from PIL import Image

from core.tests.profiles import full_account
from .models import Receipt, ReceiptScan
from .scan_inbox import prepare_scan_upload, store_scan
from .services import import_scanned_receipt
from .tests import EDEKA_TEXT, REWE_TEXT


class ScanCommandTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("bonkonto")
        self.other = get_user_model().objects.create_user("fremd")
        full_account(user=self.owner)
        full_account(user=self.other)
        self.scan = self.make_scan("white", "gray")

    def make_scan(self, *colors):
        pages = []
        for color in colors:
            image = BytesIO()
            Image.new("RGB", (120, 80), color).save(image, "JPEG")
            pages.append(SimpleUploadedFile("bon.jpg", image.getvalue(), "image/jpeg"))
        scan, created = store_scan(self.owner.pk, uuid4(), prepare_scan_upload(pages))
        self.assertTrue(created)
        return scan

    def command(self, *args, username="bonkonto", text=EDEKA_TEXT):
        out = StringIO()
        with patch("sys.stdin", TextIOWrapper(BytesIO(text.encode()))):
            call_command("scan_inbox", username, *map(str, args), stdout=out)
        return out.getvalue()

    def test_ordered_pages_to_one_purchase(self):
        self.assertTrue(self.command("list").endswith("\t2\n"))
        for page in self.scan.pages.all():
            data = self.command("page", self.scan.pk, page.position)
            with Image.open(BytesIO(base64.b64decode(data))) as image:
                self.assertEqual((image.format, image.size), ("JPEG", (page.width, page.height)))
        self.command("complete", self.scan.pk)
        self.command("complete", self.scan.pk)
        self.scan.refresh_from_db()
        self.assertEqual(self.scan.receipt, Receipt.objects.get())
        self.assertEqual(self.scan.receipt.status, Receipt.Status.CONFIRMED)
        self.assertFalse(self.scan.receipt.has_pdf)
        self.assertEqual(self.scan.pages.count(), 2)
        self.assertEqual(self.command("list"), "")
        with self.assertRaises(CommandError):
            self.command("complete", self.scan.pk, text="anderer Text")
        self.assertEqual(Receipt.objects.get().original_text, EDEKA_TEXT)

    def test_links_new_edeka_photo_to_existing_receipt_with_manually_entered_number(self):
        existing, _ = import_scanned_receipt(self.owner, "alt.txt", EDEKA_TEXT, "old-source")
        existing.receipt_number = "9876"
        existing.save(update_fields=["receipt_number"])
        self.assertIsNone(existing.receipt_time)
        text = EDEKA_TEXT.replace("Naturjoghurt", "Natur-Joghurt")

        result = self.command("complete", self.scan.pk, text=text)
        self.assertIn(f"Bereits vorhanden · Scan mit Beleg {existing.pk} verknüpft.", result)
        self.scan.refresh_from_db()
        self.assertEqual((self.scan.status, self.scan.receipt_id), (ReceiptScan.Status.COMPLETED, existing.pk))
        self.assertEqual(self.scan.pages.count(), 2)
        self.assertEqual(self.command("list"), "")
        self.assertEqual(Receipt.objects.count(), 1)
        existing.refresh_from_db()
        self.assertEqual((existing.receipt_number, existing.original_text), ("9876", EDEKA_TEXT))

        existing.status = Receipt.Status.REVIEW
        existing.save(update_fields=["status"])
        self.assertEqual(self.command("complete", self.scan.pk, text=text), result)
        with self.assertRaises(CommandError):
            self.command("complete", self.scan.pk, text=EDEKA_TEXT)
        self.assertEqual(Receipt.objects.count(), 1)

    def test_edeka_matches_require_time_branch_and_same_line_amounts(self):
        self.command("complete", self.scan.pk)
        self.scan.refresh_from_db()
        variants = [
            EDEKA_TEXT.replace("09:34 Uhr", "09:35 Uhr"),
            EDEKA_TEXT.replace("Musterweg 99", "Musterweg 98"),
            EDEKA_TEXT.replace("1,89 A", "1,79 A").replace("0,25*A", "0,35*A"),
            EDEKA_TEXT + "Datum 04.12.26 09:36 Uhr\n",
        ]
        for color, text in zip(("black", "red", "blue", "green"), variants, strict=True):
            with self.subTest(color=color):
                scan = self.make_scan(color)
                self.assertNotIn("Bereits vorhanden", self.command("complete", scan.pk, text=text))
                scan.refresh_from_db()
                self.assertNotEqual(scan.receipt_id, self.scan.receipt_id)
        self.assertEqual(Receipt.objects.count(), 5)

    def test_receipt_identity_does_not_match_another_account(self):
        foreign, _ = import_scanned_receipt(self.other, "fremd.txt", EDEKA_TEXT, "other-source")
        self.assertEqual(foreign.status, Receipt.Status.CONFIRMED)
        self.assertNotIn("Bereits vorhanden", self.command("complete", self.scan.pk))
        self.scan.refresh_from_db()
        self.assertNotEqual(self.scan.receipt_id, foreign.pk)
        self.assertEqual(Receipt.objects.count(), 2)

    def test_new_rewe_photo_matches_the_register_receipt_number_and_branch(self):
        self.command("complete", self.scan.pk, text=REWE_TEXT)
        self.scan.refresh_from_db()
        self.assertEqual(self.scan.receipt.status, Receipt.Status.CONFIRMED)
        duplicate = self.make_scan("blue")
        self.assertIn(
            "Bereits vorhanden",
            self.command("complete", duplicate.pk, text=REWE_TEXT.replace("Naturjoghurt", "Natur-Joghurt")),
        )
        duplicate.refresh_from_db()
        self.assertEqual(duplicate.receipt_id, self.scan.receipt_id)
        self.assertEqual(Receipt.objects.count(), 1)

        variants = [
            REWE_TEXT.replace("Kasse:8", "Kasse:9"),
            REWE_TEXT.replace("Musterweg 99", "Musterweg 98"),
        ]
        for color, text in zip(("black", "red"), variants, strict=True):
            scan = self.make_scan(color)
            self.assertNotIn("Bereits vorhanden", self.command("complete", scan.pk, text=text))
            scan.refresh_from_db()
            self.assertNotEqual(scan.receipt_id, self.scan.receipt_id)

    def test_existing_jpeg_page_is_exported_verbatim(self):
        image = BytesIO()
        Image.new("L", (120, 80), "white").save(image, "JPEG")
        raw = image.getvalue()
        self.scan.pages.filter(position=1).update(image=raw)
        self.assertEqual(base64.b64decode(self.command("page", self.scan.pk, 1)), raw)

    def test_private_and_failed_import_stays_pending(self):
        self.assertEqual(self.command("list", username="fremd"), "")
        with self.assertRaises(CommandError):
            self.command("page", self.scan.pk, 1, username="fremd")
        with self.assertRaises(CommandError):
            self.command("complete", self.scan.pk, username="fremd")
        with self.assertRaises(CommandError):
            self.command("complete", self.scan.pk, text="")
        self.assertTrue(self.command("list"))
        self.assertFalse(Receipt.objects.exists())
