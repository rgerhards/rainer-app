import base64
import json
from datetime import datetime
from io import StringIO
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account
from water.models import Reading, WaterMeter, WaterPhoto


class WaterMeterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(username="meter-owner")
        Account.objects.create(user=cls.user)

    def at(self, value):
        return datetime.fromisoformat(value).astimezone(timezone.get_current_timezone())

    def payload(self):
        return {
            "account": "meter-owner",
            "meters": [
                {"number": "old-1", "installed_at": None, "removed_at": "2024-06-01T00:00:00+02:00",
                 "initial_value": None, "final_value": "80.125", "manufacturer": "Hersteller",
                 "model": "Alt", "source": "Rechnung", "note": "Altgerät"},
                {"number": "new-2", "installed_at": "2024-06-01T00:00:00+02:00", "removed_at": None,
                 "initial_value": "0", "final_value": None, "manufacturer": "Hersteller",
                 "model": "Neu", "source": "Foto", "note": "Neugerät"},
            ],
        }

    def run_import(self, apply_changes=False, payload=None):
        stdin = StringIO(json.dumps(payload or self.payload()))
        output = StringIO()
        with patch("sys.stdin", stdin):
            call_command("set_water_meters", *(["--apply"] if apply_changes else []), stdout=output)
        return output.getvalue()

    def test_preview_and_apply_assign_half_open_ranges_idempotently(self):
        before = Reading.objects.create(owner=self.user, measured_at=self.at("2024-05-31T12:00:00+02:00"), value="10")
        boundary = Reading.objects.create(owner=self.user, measured_at=self.at("2024-06-01T00:00:00+02:00"), value="0")
        after = Reading.objects.create(owner=self.user, measured_at=self.at("2024-06-02T10:00:00+02:00"), value="1")
        preview = self.run_import()
        self.assertIn("Zähler neu: 2", preview)
        self.assertIn("Ablesungen zuzuordnen: 3", preview)
        self.assertEqual(WaterMeter.objects.count(), 0)
        self.assertIsNone(boundary.meter_id)

        self.run_import(apply_changes=True)
        old = WaterMeter.objects.get(number="old-1")
        new = WaterMeter.objects.get(number="new-2")
        before.refresh_from_db()
        boundary.refresh_from_db()
        after.refresh_from_db()
        self.assertEqual(before.meter_id, old.pk)
        self.assertEqual(boundary.meter_id, new.pk)
        self.assertEqual(after.meter_id, new.pk)
        self.assertEqual((boundary.value, boundary.note), (0, ""))
        output = self.run_import(apply_changes=True)
        self.assertIn("Zähler neu: 0", output)
        self.assertIn("Ablesungen zuzuordnen: 0", output)

    def test_photo_is_saved_as_jpeg_bytes(self):
        payload = self.payload()
        payload["meters"][0]["photo_jpeg_base64"] = base64.b64encode(b"\xff\xd8\xffimage\xff\xd9").decode()
        self.run_import(apply_changes=True, payload=payload)
        self.assertEqual(WaterMeter.objects.get(number="old-1").photo, b"\xff\xd8\xffimage\xff\xd9")

    def test_naive_timestamps_overlap_and_existing_assignments_are_rejected(self):
        payload = self.payload()
        payload["meters"][0]["installed_at"] = "2024-01-01T00:00:00"
        with self.assertRaisesMessage(CommandError, "Zeitzonenoffset"):
            self.run_import(payload=payload)
        payload = self.payload()
        payload["meters"][0]["removed_at"] = "2024-07-01T00:00:00+02:00"
        with self.assertRaisesMessage(CommandError, "überschneiden"):
            self.run_import(payload=payload)

        reading = Reading.objects.create(owner=self.user, measured_at=self.at("2024-06-02T10:00:00+02:00"), value="1")
        other = WaterMeter.objects.create(owner=self.user, number="other", installed_at=None, initial_value=None)
        reading.meter = other
        reading.save(update_fields=["meter"])
        with self.assertRaisesMessage(CommandError, "überschneidet"):
            self.run_import(apply_changes=True)
        other.removed_at = self.at("2023-12-01T10:00:00+01:00")
        other.save()
        payload = self.payload()
        payload["meters"][0]["installed_at"] = "2024-01-01T00:00:00+01:00"
        with self.assertRaisesMessage(CommandError, "bereits einem anderen Zähler"):
            self.run_import(apply_changes=True, payload=payload)
        self.assertEqual(WaterMeter.objects.count(), 1)


class WaterMeterTimeTests(TestCase):
    def test_for_time_uses_start_inclusive_end_exclusive_and_defers_photo(self):
        user = get_user_model().objects.create_user(username="meter-time")
        Account.objects.create(user=user)
        start = timezone.make_aware(datetime(2024, 1, 1))
        end = timezone.make_aware(datetime(2024, 2, 1))
        meter = WaterMeter.objects.create(owner=user, number="meter", installed_at=start,
                                          removed_at=end, initial_value=None, photo=b"large")
        self.assertEqual(WaterMeter.for_time(user, start).pk, meter.pk)
        self.assertIsNone(WaterMeter.for_time(user, end))
        self.assertIn("photo", WaterMeter.for_time(user, start).get_deferred_fields())


class WaterMeterWebTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = Account.objects.create(user=create(username="owner"))
        cls.other = Account.objects.create(user=create(username="other"))

    def setUp(self):
        self.client.force_login(self.owner.user)
        session = self.client.session
        session["account_epoch"] = self.owner.epoch
        session.save()

    def at(self, value):
        return timezone.make_aware(datetime.fromisoformat(value))

    def test_create_edit_and_delete_unlinked_meter_in_adjacent_period(self):
        existing = WaterMeter.objects.create(
            owner=self.owner.user, number="alt", removed_at=self.at("2025-01-02T10:00"),
        )
        index = reverse("water:meters")
        create = reverse("water:meter_create")
        self.assertContains(self.client.get(index), reverse("master_data"))
        self.assertContains(self.client.get(index), create)
        self.assertContains(self.client.post(create, {
            "number": "neu", "installed_at": "2025-01-02T09:00", "initial_value": "0,125",
        }), "überschneidet sich")
        data = {"number": "neu", "installed_at": "2025-01-02T10:00", "initial_value": "0,125"}
        self.assertRedirects(self.client.post(create, data), index)
        meter = WaterMeter.objects.get(owner=self.owner.user, number="neu")
        self.assertEqual(str(meter.initial_value), "0.125")
        self.assertEqual(WaterMeter.for_time(self.owner.user, existing.removed_at), meter)
        self.assertRedirects(self.client.post(reverse("water:meter_edit", args=[meter.pk]), {
            **data, "manufacturer": "Messgeräte",
        }), index)
        meter.refresh_from_db()
        self.assertEqual(meter.manufacturer, "Messgeräte")
        delete = reverse("water:meter_delete", args=[meter.pk])
        self.assertContains(self.client.get(delete), "endgültig löschen")
        self.assertRedirects(self.client.post(delete), index)
        self.assertFalse(WaterMeter.objects.filter(pk=meter.pk).exists())

    def test_rejects_reassigning_legacy_readings(self):
        reading = Reading.objects.create(
            owner=self.owner.user, measured_at=self.at("2025-01-02T10:00"), value="10",
        )
        create = reverse("water:meter_create")
        self.assertContains(self.client.post(create, {"number": "neu"}), "bereits Ablesungen oder Fotos")
        self.assertRedirects(self.client.post(create, {
            "number": "neu", "installed_at": "2025-01-03T10:00",
        }), reverse("water:meters"))
        reading.refresh_from_db()
        self.assertIsNone(reading.meter_id)
        self.assertEqual(reading.value, 10)

    def test_protects_assigned_readings_photos_limits_and_owner(self):
        meter = WaterMeter.objects.create(owner=self.owner.user, number="alt", photo=b"Zaehlerfoto")
        foreign = WaterMeter.objects.create(owner=self.other.user, number="fremd")
        reading = Reading.objects.create(
            owner=self.owner.user, meter=meter, measured_at=self.at("2025-01-02T10:00"), value="10",
        )
        photo = WaterPhoto.objects.create(
            owner=self.owner.user, meter=meter, measured_at=reading.measured_at,
            capture_id=uuid4(), image=b"Ablesefoto", reading=reading,
        )
        edit = reverse("water:meter_edit", args=[meter.pk])
        self.assertContains(self.client.post(edit, {
            "number": "alt", "removed_at": "2025-01-02T10:00",
        }), "außerhalb des neuen Zeitraums")
        self.assertContains(self.client.post(edit, {"number": "alt", "initial_value": "11"}), "über einer vorhandenen Ablesung")
        self.assertContains(self.client.post(edit, {"number": "alt", "final_value": "9"}), "unter einer vorhandenen Ablesung")
        self.assertRedirects(self.client.post(edit, {"number": "alt", "note": "Geprüft"}), reverse("water:meters"))
        meter.refresh_from_db()
        self.assertEqual((meter.note, bytes(meter.photo)), ("Geprüft", b"Zaehlerfoto"))
        delete = reverse("water:meter_delete", args=[meter.pk])
        self.assertRedirects(self.client.post(delete), reverse("water:meters"))
        self.assertTrue(WaterMeter.objects.filter(pk=meter.pk).exists())
        reading.delete()
        self.assertRedirects(self.client.post(delete), reverse("water:meters"))
        photo.refresh_from_db()
        self.assertEqual(photo.meter_id, meter.pk)
        for action in ("meter_edit", "meter_delete"):
            self.assertEqual(self.client.post(reverse(f"water:{action}", args=[foreign.pk]), {"number": "neu"}).status_code, 404)

    def test_overview_links_safe_photo_ids(self):
        reading = Reading.objects.create(owner=self.owner.user, measured_at=self.at("2025-01-02T10:00"), value="10")
        photo = WaterPhoto.objects.create(
            owner=self.owner.user, measured_at=reading.measured_at, reading=reading, capture_id=uuid4(), image=b"photo",
        )
        response = self.client.get(reverse("water:overview"))
        self.assertContains(response, "<summary>Verwalten</summary>", html=True)
        self.assertContains(response, reverse("water:reading_photo", args=[photo.pk]), count=2)
