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
from .models import Receipt
from .scan_inbox import prepare_scan_upload, store_scan
from .tests import EDEKA_TEXT


class ScanCommandTests(TestCase):
    def setUp(self):
        owner = get_user_model().objects.create_user("bonkonto")
        full_account(user=owner)
        full_account(user=get_user_model().objects.create_user("fremd"))
        pages = []
        for color in ("white", "gray"):
            image = BytesIO()
            Image.new("RGB", (120, 80), color).save(image, "JPEG")
            pages.append(SimpleUploadedFile("bon.jpg", image.getvalue(), "image/jpeg"))
        self.scan, _ = store_scan(owner.pk, uuid4(), prepare_scan_upload(pages))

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
