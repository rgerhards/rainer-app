import json
from datetime import datetime, timezone
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from core.tests.profiles import full_account

from .assisted import import_batch
from .models import PaybackMessage


class PaybackChatImportTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("testperson")
        self.account = full_account(user=self.owner)
        self.row = {
            "message_id": "19b7c3e91c30a2f1",
            "gmail_from": "service@payback.de",
            "received_at": "2025-01-02T18:21:04+01:00",
            "html": "<td>Dein &deg;Punktestand betr&auml;gt jetzt:</td><td>1.234 &deg;P</td>",
        }

    def payload(self, rows):
        return json.dumps({"format": "payback-chat-v1", "meldungen": rows}).encode("utf-8")

    def submit(self, *rows, owner=None):
        return import_batch(owner or self.owner, BytesIO(self.payload(rows)))

    def test_import_command_stores_only_the_parsed_observation(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "payback.json"
            path.write_bytes(self.payload([self.row]))
            call_command("import_assisted", self.owner.username, path, stdout=StringIO())
        observation = PaybackMessage.objects.get()
        self.assertEqual(observation.owner, self.owner)
        self.assertEqual(observation.message_id, self.row["message_id"])
        self.assertEqual(observation.points, 1234)
        self.assertEqual(observation.received_at, datetime(2025, 1, 2, 17, 21, 4, tzinfo=timezone.utc))

    def test_import_through_the_web_upload(self):
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()
        upload = SimpleUploadedFile("payback.json", self.payload([self.row]), content_type="application/json")
        response = self.client.post(reverse("purchases:assisted_upload"), {"datei": upload}, secure=True)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(PaybackMessage.objects.get(owner=self.owner).points, 1234)

    def test_retries_match_by_owner_message_id_points_and_timestamp(self):
        self.submit(self.row)
        repeated = {
            **self.row,
            "message_id": self.row["message_id"].upper(),
            "received_at": "2025-01-02T17:21:04Z",
            "html": self.row["html"].replace("1.234", "1234"),
        }
        result = self.submit(repeated)
        self.assertEqual((result.imported, result.existing), (0, 1))
        another_owner = get_user_model().objects.create_user("andereperson")
        result = self.submit(repeated, owner=another_owner)
        self.assertEqual((result.imported, result.existing), (1, 0))
        self.assertEqual(PaybackMessage.objects.count(), 2)

    def test_conflicting_duplicates_roll_back_batch(self):
        for conflict in (
            {"html": self.row["html"].replace("1.234", "11")},
            {"received_at": "2025-01-02T17:21:05Z"},
        ):
            with self.subTest(conflict=conflict):
                with self.assertRaisesRegex(ValueError, "derselben Nachrichten-ID"):
                    self.submit(self.row, {**self.row, **conflict})
                self.assertFalse(PaybackMessage.objects.exists())

    def test_conflict_with_saved_message_keeps_original(self):
        self.submit(self.row)
        other_message = {**self.row, "message_id": "f0"}
        conflict = {**self.row, "html": self.row["html"].replace("1.234", "11")}
        with self.assertRaisesRegex(ValueError, "derselben Nachrichten-ID"):
            self.submit(other_message, conflict)
        self.assertEqual(PaybackMessage.objects.get().points, 1234)

    def test_rejects_malformed_and_ambiguous_messages(self):
        invalid_fields = (
            {"message_id": "Gmail-123"},
            {"gmail_from": "PAYBACK <service@payback.de>"},
            {"gmail_from": "service@payback.de.example.org"},
            {"received_at": "2025-01-02T18:21:04"},
            {"received_at": "2025-01-02T18:21:04+01:60"},
            {"received_at": "2025-02-31T18:21:04+01:00"},
            {"received_at": "2099-01-02T18:21:04+01:00"},
            {"html": "<td>Gesamt 2 &deg;P</td>"},
            {"html": self.row["html"] + self.row["html"].replace("1.234", "11")},
            {"html": self.row["html"].replace("1.234", "2147483648")},
            {"points": 1234},
        )
        for invalid in invalid_fields:
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    self.submit({**self.row, **invalid})
        self.assertFalse(PaybackMessage.objects.exists())
