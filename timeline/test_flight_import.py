import json
from datetime import datetime, timedelta, timezone

from django.contrib.auth import get_user_model
from django.test import TestCase

from .flight_import import import_adsblol
from .models import Flight


REFERENCE = datetime(2026, 6, 1, 8, tzinfo=timezone.utc)


def _point(offset, latitude, longitude, altitude, speed, callsign=None):
    return [offset, latitude, longitude, altitude, speed, None, 0, None,
            {"flight": callsign} if callsign is not None else None]


class AdsblolImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user("test-flight-owner")
        cls.other_owner = users.create_user("test-flight-other")

    def payload(self):
        return {
            "icao": "000abc", "timestamp": REFERENCE.timestamp(), "r": "D-TEST", "t": "A320",
            "trace": [
                _point(0, 40, 0, "ground", 10, "TST999"),
                _point(60, 41, 1, "ground", 15, "TST123  "),
                _point(90.25, 41.5, 1.5, 1000, 130.5),
                _point(120, 42, 2, None, None, "TST123"),
                _point(180, 43, 3, 3000, 250, "TST999"),
            ],
        }

    def import_trace(self, payload=None, owner=None, **options):
        return import_adsblol(owner or self.owner, json.dumps(payload or self.payload()).encode(), **{
            "day": REFERENCE.date(),
            "start": REFERENCE + timedelta(seconds=60),
            "end": REFERENCE + timedelta(seconds=120),
            "origin": "fra", "destination": "muc", "number": "xx123", "callsign": "tst123",
            "source_url": "https://example.test/archive/trace_full_000abc.json",
            **options,
        })

    def test_selected_endpoints_sparse_callsign_and_sample_units(self):
        end = REFERENCE + timedelta(seconds=120)
        flight, created = self.import_trace(
            end=end.astimezone(timezone(timedelta(hours=2))),
        )

        self.assertTrue(created)
        self.assertEqual(flight.owner, self.owner)
        self.assertEqual(flight.day, REFERENCE.date())
        self.assertEqual((flight.origin, flight.destination, flight.number, flight.callsign), ("FRA", "MUC", "XX123", "TST123"))
        self.assertEqual((flight.icao, flight.registration, flight.aircraft_type), ("000abc", "D-TEST", "A320"))
        self.assertEqual(flight.provider, Flight.Provider.ADSB_LOL)
        self.assertEqual(flight.started_at, REFERENCE + timedelta(seconds=60))
        self.assertEqual(flight.ended_at, end)
        self.assertEqual(flight.samples, [
            [REFERENCE.timestamp() + 60, 41, 1, "ground", 15],
            [REFERENCE.timestamp() + 90.25, 41.5, 1.5, 1000, 130.5],
            [REFERENCE.timestamp() + 120, 42, 2, None, None],
        ])

    def test_overlapping_reimport_keeps_existing_trace_and_is_owner_scoped(self):
        flight, _ = self.import_trace()
        repeat, created = self.import_trace(start=REFERENCE + timedelta(seconds=90))
        other, other_created = self.import_trace(owner=self.other_owner)

        self.assertFalse(created)
        self.assertEqual(repeat.pk, flight.pk)
        self.assertEqual(repeat.samples, flight.samples)
        self.assertTrue(other_created)
        self.assertNotEqual(other.pk, flight.pk)
        self.assertEqual(Flight.objects.count(), 2)

    def test_conflicting_overlap_does_not_replace_the_saved_flight(self):
        flight, _ = self.import_trace()
        with self.assertRaisesRegex(ValueError, "anderen Angaben"):
            self.import_trace(number="XX321")

        payload = self.payload()
        payload["trace"][2][1] = 45
        with self.assertRaisesRegex(ValueError, "abweichende Positionspunkte"):
            self.import_trace(payload)

        payload = self.payload()
        payload["trace"].append(_point(155, 42.5, 2.5, 3500, 300, "TST123"))
        with self.assertRaisesRegex(ValueError, "neue oder abweichende Positionspunkte"):
            self.import_trace(payload, end=REFERENCE + timedelta(seconds=155))

        self.assertEqual(Flight.objects.get().samples, flight.samples)

    def test_rejects_an_ambiguous_or_unverified_callsign(self):
        payload = self.payload()
        payload["trace"][2][8] = {"flight": "TST999"}
        with self.assertRaisesRegex(ValueError, "Rufzeichen"):
            self.import_trace(payload)
        with self.assertRaisesRegex(ValueError, "Rufzeichen"):
            self.import_trace(callsign="TST321")
        self.assertFalse(Flight.objects.exists())

    def test_rejects_malformed_samples_and_invalid_selection(self):
        payload = self.payload()
        payload["trace"][2][1] = 100
        with self.assertRaisesRegex(ValueError, "Positionspunkt"):
            self.import_trace(payload)
        with self.assertRaisesRegex(ValueError, "Zeitzone"):
            self.import_trace(start=REFERENCE.replace(tzinfo=None))
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            self.import_trace(source_url="http://example.test/archive")
        self.assertFalse(Flight.objects.exists())
