import gzip
import json
from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone as django_timezone

from core.tests.profiles import full_account

from .models import Flight


START = datetime(2026, 6, 1, 8, tzinfo=timezone.utc)
NS = {"g": "http://www.topografix.com/GPX/1/1"}


def _trace():
    return json.dumps({
        "icao": "000abc", "timestamp": START.timestamp(), "r": "D-TEST", "t": "A320",
        "trace": [
            [0, 40, 0, "ground", 10, None, 0, None, {"flight": "OTHER"}],
            [60, 41, 1, "ground", 15, None, 0, None, {"flight": "TST123"}],
            [90, 41.5, 1.5, 1000, 130.5],
            [210, 42, 2, None, None],
            [240, 42.5, 2.5, 3000, 250],
            [300, 43, 3, "ground", 10, None, 0, None, {"flight": "OTHER"}],
        ],
    }).encode()


class FlightViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user("flight-view-owner")
        cls.other_owner = users.create_user("flight-view-other")
        cls.account = full_account(user=cls.owner)

    def setUp(self):
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()

    def _post_import(self, raw, **overrides):
        return self.client.post(reverse("timeline:flight_import"), {
            "trace": SimpleUploadedFile("trace_full_000abc.json", raw, content_type="application/json"),
            "day": "2026-06-02", "start": "2026-06-01T08:01", "end": "2026-06-01T08:04",
            "origin": "fra", "destination": "muc", "number": "xx123", "callsign": "tst123",
            **overrides,
        })

    def test_import_uses_utc_window_and_default_source_for_both_json_and_gzip(self):
        day_url = f"{reverse('timeline:overview')}?tag=2026-06-02"
        import_url = f"{reverse('timeline:flight_import')}?tag=2026-06-02"
        self.assertContains(self.client.get(day_url), f'href="{import_url}"')
        form_page = self.client.get(import_url)
        self.assertContains(form_page, "v2026.06.02-planes-readsb-prod-0")
        self.assertContains(form_page, 'id="flight-import-form"')
        with django_timezone.override("Europe/Berlin"):
            self.assertRedirects(self._post_import(_trace()), day_url + "#flight-archive")
            self.assertRedirects(self._post_import(gzip.compress(_trace())), day_url + "#flight-archive")

        flight = Flight.objects.get(owner=self.owner)
        self.assertEqual(flight.started_at, START + timedelta(minutes=1))
        self.assertEqual(flight.ended_at, START + timedelta(minutes=4))
        self.assertEqual(len(flight.samples), 4)
        self.assertIn("v2026.06.01-planes-readsb-prod-0", flight.source_url)
        response = self.client.get(day_url)
        self.assertContains(response, "ADS-B · Flugzeug")
        self.assertContains(response, "Geschätzte Verbindung über ADS-B-Lücke")
        self.assertContains(response, "Rufzeichen TST123")
        self.assertContains(response, "ODbL 1.0")
        self.client.post(day_url, {"flight_mode": "off"})
        hidden = self.client.get(day_url)
        self.assertNotContains(hidden, "timeline-source-aircraft")
        self.assertContains(hidden, "Rufzeichen TST123")

    def test_rejects_bad_interval_bad_callsign_and_broken_gzip(self):
        invalid_interval = self._post_import(_trace(), end="2026-06-01T08:00")
        self.assertContains(invalid_interval, "Das Ende muss nach dem Beginn liegen.")
        invalid_callsign = self._post_import(_trace(), callsign="UNKNOWN")
        self.assertContains(invalid_callsign, "Das Rufzeichen ist im gewählten Abschnitt nicht eindeutig belegt.")
        invalid_gzip = self._post_import(b"\x1f\x8b")
        self.assertContains(invalid_gzip, "Die komprimierte Flugspur ist beschädigt.")
        self.assertFalse(Flight.objects.exists())

    def test_gpx_download_preserves_observations_and_splits_gaps(self):
        self._post_import(_trace())
        flight = Flight.objects.get(owner=self.owner)
        response = self.client.get(reverse("timeline:flight_gpx", args=[flight.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Content-Type"], "application/gpx+xml")
        self.assertIn("attachment", response.headers["Content-Disposition"])
        self.assertIn("no-store", response.headers["Cache-Control"])

        gpx = ElementTree.fromstring(response.content)
        self.assertEqual(gpx.attrib["creator"], "Family")
        segments = gpx.findall("g:trk/g:trkseg", NS)
        self.assertEqual([len(segment) for segment in segments], [2, 2])
        points = gpx.findall(".//g:trkpt", NS)
        self.assertEqual(points[0].findtext("g:time", namespaces=NS), "2026-06-01T08:01:00Z")
        self.assertIsNone(points[0].find("g:ele", NS))
        self.assertEqual(points[1].findtext("g:ele", namespaces=NS), "304.800")
        self.assertIsNone(points[2].find("g:ele", NS))
        copyright_info = gpx.find("g:metadata/g:copyright", NS)
        self.assertEqual(copyright_info.attrib["author"], "adsb.lol")
        self.assertIn("/odbl/1-0/", copyright_info.findtext("g:license", namespaces=NS))

    def test_archive_export_and_delete_are_owner_scoped(self):
        self._post_import(_trace())
        flight = Flight.objects.get(owner=self.owner)
        private_flight = Flight.objects.get(pk=flight.pk)
        private_flight.pk = None
        private_flight.owner = self.other_owner
        private_flight.number = "PRIVATE999"
        private_flight.save()

        day_url = f"{reverse('timeline:overview')}?tag=2026-06-02"
        self.assertNotContains(self.client.get(day_url), private_flight.number)
        private_delete = reverse("timeline:flight_delete", args=[private_flight.pk])
        self.assertEqual(self.client.get(reverse("timeline:flight_gpx", args=[private_flight.pk])).status_code, 404)
        self.assertEqual(self.client.get(private_delete).status_code, 404)
        self.assertEqual(self.client.post(private_delete).status_code, 404)

        delete = reverse("timeline:flight_delete", args=[flight.pk])
        self.assertContains(self.client.get(delete), 'id="flight-delete-form"')
        self.assertTrue(Flight.objects.filter(pk=flight.pk).exists())
        self.assertRedirects(self.client.post(delete), day_url + "#flight-archive")
        self.assertFalse(Flight.objects.filter(pk=flight.pk).exists())
        self.assertTrue(Flight.objects.filter(pk=private_flight.pk).exists())
