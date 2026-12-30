from datetime import date, time
from unittest import SkipTest

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase

if "vacations" not in settings.APP_MODULES:
    raise SkipTest("Reisen deaktiviert")

from .itinerary_forms import ItineraryForm, StageForm
from .itinerary_models import Itinerary, Stage
from .models import Accommodation, Destination, PlanningDraft, Vacation, VacationSource


class ItineraryFormTests(TestCase):
    def test_partial_plan_and_travel_mode(self):
        form = ItineraryForm({"flight": "True", "roundtrip": "on", "end_date": "2027-01-03"})
        self.assertTrue(form.is_valid(), form.errors)
        itinerary = form.save(commit=False)
        self.assertTrue(itinerary.flight)
        self.assertTrue(itinerary.roundtrip)
        self.assertIsNone(itinerary.start_date)
        self.assertEqual(itinerary.gaps([]), [])

        form = ItineraryForm({"flight": "False"}, instance=itinerary)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertFalse(form.save(commit=False).flight)

    def test_reversed_itinerary_dates(self):
        form = ItineraryForm({"start_date": "2027-01-04", "end_date": "2027-01-03"})
        self.assertFalse(form.is_valid())
        self.assertIn("end_date", form.errors)

    def test_stage_validation(self):
        for values, expected_error in [
            ({"latitude": "13.2"}, "longitude"),
            ({"latitude": "90.1", "longitude": "2.3"}, "latitude"),
            ({"latitude": "0", "longitude": "-180.01"}, "longitude"),
            ({"check_in": "2027-01-04", "check_out": "2027-01-04"}, "check_out"),
            ({"time": "00:00"}, "time"),
            ({"position": "-1"}, "position"),
            ({"link": "ftp://example.org/hotel"}, "link"),
        ]:
            with self.subTest(values=values):
                form = StageForm({"title": "Station", **values})
                self.assertFalse(form.is_valid())
                self.assertIn(expected_error, form.errors)

        form = StageForm({
            "title": "Station", "latitude": "0", "longitude": "0", "link": "example.org",
            "day": "2027-01-04", "time": "08:15",
        })
        self.assertTrue(form.is_valid(), form.errors)
        stage = form.save(commit=False)
        self.assertEqual(stage.link, "https://example.org")
        self.assertEqual((stage.latitude, stage.longitude), (0, 0))
        self.assertEqual(stage.position, 0)
        self.assertEqual((stage.day, stage.time), (date(2027, 1, 4), time(8, 15)))


class ItineraryGapTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("planner")
        self.draft = PlanningDraft.objects.create(space=Destination.objects.create(owner=self.owner, title="Reise"))
        self.itinerary = Itinerary.objects.create(
            draft=self.draft, start_date=date(2027, 1, 3), end_date=date(2027, 1, 13),
        )

    def test_clipped_overlapping_and_adjacent_lodgings(self):
        stages = [
            Stage(lodging="A", check_in=date(2027, 1, 1), check_out=date(2027, 1, 5)),
            Stage(lodging="B", check_in=date(2027, 1, 4), check_out=date(2027, 1, 6)),
            Stage(lodging="C", check_in=date(2027, 1, 6), check_out=date(2027, 1, 8)),
            Stage(lodging="D", check_in=date(2027, 1, 10), check_out=date(2027, 1, 20)),
            Stage(lodging="E", check_in=date(2027, 1, 8)),
            Stage(check_in=date(2027, 1, 8), check_out=date(2027, 1, 10)),
        ]
        self.assertEqual(self.itinerary.gaps(reversed(stages)), [(date(2027, 1, 8), date(2027, 1, 10))])

    def test_linked_vacation_counts_only_dated_stays_when_requested(self):
        vacation = Vacation.objects.create(
            source=VacationSource.objects.create(owner=self.owner, checksum="trip"),
            first_line=1, last_line=1, start_date=self.itinerary.start_date, end_date=self.itinerary.end_date,
        )
        self.draft.vacation = vacation
        self.draft.save(update_fields=["vacation"])
        stay = vacation.stays.create(accommodation=Accommodation.objects.create(owner=self.owner, name="Hotel"))
        full_gap = [(self.itinerary.start_date, self.itinerary.end_date)]
        self.assertEqual(self.itinerary.gaps([], include_vacation_stays=True), full_gap)

        arrival, departure = date(2027, 1, 5), date(2027, 1, 10)
        stay.invoices.create(
            scan=b"invoice", checksum="0" * 64, filename="hotel.pdf", total=120,
            arrival=arrival, departure=departure,
        )
        self.assertEqual(self.itinerary.gaps([]), full_gap)
        self.assertEqual(
            self.itinerary.gaps([], include_vacation_stays=True),
            [(self.itinerary.start_date, arrival), (departure, self.itinerary.end_date)],
        )
