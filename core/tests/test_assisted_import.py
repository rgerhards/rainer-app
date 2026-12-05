import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import TestCase

from accounts.models import Account
from purchases.models import Receipt


class AssistedImportTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("testperson")
        Account.objects.create(user=self.owner)
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "privat.json"
        self.row = {"message_id": "synthetic-01", "filename": "Netto_Kassenbon_test.pdf",
                    "text": "Netto Marken-Discount\nBeispielartikel 2,00 B\nSUMME 3,00"}

    def submit(self, rows, user="testperson"):
        self.path.write_text(json.dumps({"format": "netto-chat-v1", "belege": rows}))
        call_command("import_assisted", user, self.path, stdout=StringIO())

    def test_unbalanced_text_is_reviewed_and_retry_does_not_duplicate(self):
        self.submit([self.row])
        self.submit([self.row])
        receipt = Receipt.objects.get()
        self.assertEqual(receipt.status, Receipt.Status.REVIEW)
        self.assertEqual(receipt.owner, self.owner)
        self.assertEqual(receipt.original_text, self.row["text"])

    def test_invalid_second_row_rolls_back_first(self):
        with self.assertRaises(CommandError):
            self.submit([self.row, {}])
        self.assertFalse(Receipt.objects.exists())

    def test_emergency_account_and_unknown_owner_are_denied(self):
        admin = get_user_model().objects.create_user("not-admin")
        Account.objects.create(user=admin, emergency=True)
        for name in ("not-admin", "unbekannt"):
            with self.assertRaises(CommandError):
                self.submit([self.row], user=name)
        self.assertFalse(Receipt.objects.exists())

    def test_equal_filenames_in_one_message_need_distinct_part_ids(self):
        for parts in ((None, None), (None, "2"), ("1", "1")):
            with self.assertRaises(CommandError):
                self.submit([{**self.row, "part_id": part} for part in parts])
            self.assertFalse(Receipt.objects.exists())
        self.submit([{**self.row, "part_id": part} for part in ("1", "2")])
        self.assertEqual(Receipt.objects.filter(owner=self.owner).count(), 2)

    def test_only_mailbox_checked_command_records_the_sender(self):
        sender = "info@kundenkonto.netto-online.de"
        self.submit([{**self.row, "gmail_from": sender}])
        self.assertEqual(Receipt.objects.get().gmail_sender, "")
        call_command("import_assisted", "testperson", self.path, gmail_verified=True, stdout=StringIO())
        self.assertEqual(Receipt.objects.get().gmail_sender, sender)
        self.path.write_text(json.dumps({"format": "netto-chat-v1", "belege": [
            {**self.row, "message_id": "untrusted", "gmail_from": "unknown@example.org"}
        ]}))
        with self.assertRaises(CommandError):
            call_command("import_assisted", "testperson", self.path, gmail_verified=True, stdout=StringIO())
        self.assertEqual(Receipt.objects.count(), 1)
