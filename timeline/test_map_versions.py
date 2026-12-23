import os
from datetime import date, timedelta
from hashlib import sha256
from io import BytesIO
from unittest import skipUnless
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext

from accounts.models import Account

from .import_google import import_google_timeline
from .map_versions import google_version, health_version
from .models import TimelineRecord
from .test_import import DAY, POS, VISIT
from .test_inspect_google import export_bytes


class GoogleVersionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user("google-version")
        cls.other = get_user_model().objects.create_user("google-version-other")
        Account.objects.create(user=cls.owner)
        Account.objects.create(user=cls.other)

    def import_export(self, document, owner=None):
        data = export_bytes(document)
        import_google_timeline(owner or self.owner, BytesIO(data), expected_sha256=sha256(data).hexdigest())

    def test_import_changes_version_but_duplicate_occurrences_do_not(self):
        initial = google_version(self.owner, DAY)
        self.import_export({"semanticSegments": [VISIT]}, self.other)
        self.assertEqual(google_version(self.owner, DAY), initial)
        self.import_export({"semanticSegments": [VISIT]})
        with CaptureQueriesContext(connection) as queries:
            imported = google_version(self.owner, DAY)
        self.assertNotEqual(imported, initial)
        self.assertEqual(len(queries), 1)
        for column in ("payload", "latitude", "longitude"):
            self.assertNotIn(column, queries[0]["sql"])

        self.import_export({"semanticSegments": [VISIT], "userLocationProfile": {}})
        self.assertEqual(google_version(self.owner, DAY), imported)
        self.import_export({"semanticSegments": [], "rawSignals": [POS]})
        self.assertNotEqual(google_version(self.owner, DAY), imported)
        self.assertEqual(google_version(self.owner, DAY - timedelta(days=2)), initial)
        TimelineRecord.objects.filter(owner=self.owner).delete()
        self.assertEqual(google_version(self.owner, DAY), initial)


class MissingHealthVersionTests(SimpleTestCase):
    def test_optional_health_module(self):
        with patch("timeline.health_fallback.apps.is_installed", return_value=False):
            self.assertIsNone(health_version(None, DAY))


@skipUnless(apps.is_installed("health"), "Health is an optional module.")
class HealthVersionTests(TestCase):
    day = date(2025, 1, 3)
    index = "synthetic-map-version-index"

    def setUp(self):
        from health.google import data_cipher

        self.key = Fernet.generate_key().decode()
        environment = patch.dict(os.environ, {"GOOGLE_HEALTH_FERNET_KEYS": self.key})
        environment.start()
        self.addCleanup(environment.stop)
        self.cipher = data_cipher()
        self.owner = get_user_model().objects.create_user("health-version")

    def workout(self, day, *, owner=None, has_file=True):
        from health.archive_api import archive_key
        from health.models import ArchiveMeasurement, ArchiveStream, ExerciseRoute, GoogleHealthConnection

        grant, _ = GoogleHealthConnection.objects.get_or_create(owner=owner or self.owner, defaults={
            "archive_authorized": True,
            "routes_authorized": True,
            "encrypted_archive_key": self.cipher.encrypt(self.index.encode()),
            "encrypted_google_user_id": self.cipher.encrypt(b"123"),
            "encrypted_refresh_token": self.cipher.encrypt(b"synthetic-token"),
        })
        stream, _ = ArchiveStream.objects.get_or_create(connection=grant, kind="exercise")
        day_key = archive_key(self.index, "day", day.isoformat())
        measurement = ArchiveMeasurement.objects.create(
            stream=stream, source_key=day_key, day_key=day_key, encrypted_payload=self.cipher.encrypt(b"summary"),
        )
        return ExerciseRoute.objects.create(
            measurement=measurement, encrypted_identifier=self.cipher.encrypt(b"123"), revision="revision",
            file_revision="revision" if has_file else "", pending=not has_file,
            encrypted_tcx=self.cipher.encrypt(b"route") if has_file else None,
        )

    def test_versions_scope_owner_and_nearby_days_and_read_only_archive_key(self):
        from health.google import decrypt

        self.workout(self.day, owner=get_user_model().objects.create_user("health-other"))
        self.workout(self.day + timedelta(days=3))
        route = self.workout(self.day, has_file=False)
        self.assertIsNone(health_version(self.owner, self.day))
        route.encrypted_tcx = self.cipher.encrypt(b"route")
        route.save(update_fields=["encrypted_tcx"])
        original = health_version(self.owner, self.day)
        self.assertIsNotNone(original)
        with (
            patch("health.google.decrypt", wraps=decrypt) as decrypt_spy,
            CaptureQueriesContext(connection) as queries,
        ):
            self.assertEqual(health_version(self.owner, self.day), original)
        decrypt_spy.assert_called_once()
        for query in queries:
            projection = query["sql"].split(" FROM ", maxsplit=1)[0]
            self.assertNotIn("encrypted_payload", projection)
            self.assertNotIn("encrypted_tcx", projection)

        self.workout(self.day + timedelta(days=2))
        with_neighbor = health_version(self.owner, self.day)
        self.assertNotEqual(with_neighbor, original)
        self.workout(self.day - timedelta(days=3))
        self.assertEqual(health_version(self.owner, self.day), with_neighbor)

    @skipUnless(connection.vendor == "postgresql", "Exact tuple versions require PostgreSQL.")
    def test_replacements_change_version_while_application_revisions_stay_equal(self):
        from health.models import ArchiveMeasurement, ExerciseRoute

        route = self.workout(self.day)
        original = health_version(self.owner, self.day)
        ArchiveMeasurement.objects.filter(pk=route.measurement_id).update(encrypted_payload=self.cipher.encrypt(b"changed"))
        updated_summary = health_version(self.owner, self.day)
        self.assertNotEqual(updated_summary, original)
        ExerciseRoute.objects.filter(pk=route.pk).update(encrypted_tcx=self.cipher.encrypt(b"other"))
        self.assertNotEqual(health_version(self.owner, self.day), updated_summary)

    def test_consent_key_changes_and_deletions_invalidate_previous_version(self):
        route = self.workout(self.day)
        grant = route.measurement.stream.connection
        original = health_version(self.owner, self.day)
        with patch.dict(os.environ, {"GOOGLE_HEALTH_FERNET_KEYS": "invalid"}):
            self.assertIsNone(health_version(self.owner, self.day))
        with patch.dict(os.environ, {"GOOGLE_HEALTH_FERNET_KEYS": f"{Fernet.generate_key().decode()} {self.key}"}):
            self.assertNotEqual(health_version(self.owner, self.day), original)
        grant.routes_authorized = False
        grant.save(update_fields=["routes_authorized"])
        self.assertNotEqual(health_version(self.owner, self.day), original)
        grant.archive_authorized = False
        grant.save(update_fields=["archive_authorized"])
        self.assertIsNone(health_version(self.owner, self.day))
        grant.archive_authorized = True
        grant.save(update_fields=["archive_authorized"])
        self.assertIsNotNone(health_version(self.owner, self.day))
        route.delete()
        self.assertIsNone(health_version(self.owner, self.day))
