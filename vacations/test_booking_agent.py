from datetime import timedelta
from unittest import SkipTest

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account
from core.agents import digest, new_token
from core.models import AgentToken

if "vacations" not in settings.APP_MODULES:
    raise SkipTest("Urlaubshistorie ist in diesem Lauf deaktiviert.")

from .models import Destination, Itinerary, PlanningDraft, Stage, Vacation, VacationSource


class BookingAgentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = Account.objects.create(user=create(username="owner"), module_keys=["vacations"])
        cls.other = create(username="other")
        cls.draft = PlanningDraft.objects.create(
            space=Destination.objects.create(owner=cls.owner.user, title="Inselreise"),
        )

    def post(self, draft=None, scope="vacations.booking_import", kind="flight", **changes):
        token = new_token()
        AgentToken.objects.create(
            name="Booking test", account=self.owner, account_epoch=self.owner.epoch,
            token_digest=digest(token), scopes=[scope], expires_at=timezone.now() + timedelta(minutes=5),
        )
        client = Client(headers={"Authorization": f"Bearer {token}"}, enforce_csrf_checks=True)
        url = reverse("vacations:booking_import", args=[(draft or self.draft).pk])
        fields = {
            "start_date": "2027-05-01", "end_date": "2027-05-10", "roundtrip": True,
            "goal": "Insel", "arrival_place": "Hafen", "departure_place": "Hafen",
            "arrival_flight_number": "AB 10", "departure_flight_number": "AB 11 / AB 12",
            "arrival_details": "Privater Buchungstext", "departure_details": "Umstieg",
        } if kind == "flight" else {
            "title": "Hotel Sonne", "check_in": "2027-05-01", "check_out": "2027-05-04",
            "notes": "Privater Buchungstext",
        }
        data = {"booking_id": "example-" + kind, "kind": kind, "fields": fields | changes}
        response = client.post(url, data, content_type="application/json")
        self.assertNotIn(b"Privater Buchungstext", response.content)
        return response.status_code

    def test_import_replay_and_conflicting_reuse(self):
        for kind in ("flight", "hotel"):
            self.assertEqual(self.post(kind=kind), 201)
            self.assertEqual(self.post(kind=kind), 200)
        self.assertEqual(self.post(arrival_details="changed"), 409)
        plan = Itinerary.objects.get(draft=self.draft)
        self.assertTrue(plan.flight and plan.roundtrip)
        self.assertEqual(plan.arrival_details, "Privater Buchungstext")
        self.assertEqual(plan.departure_flight_number, "AB 11 / AB 12")
        stage = Stage.objects.get(draft=self.draft)
        self.assertEqual(str(stage.check_out), "2027-05-04")
        self.assertEqual(stage.notes, "Privater Buchungstext")

    def test_only_private_owned_drafts_and_booking_scope(self):
        foreign = PlanningDraft.objects.create(space=Destination.objects.create(owner=self.other, title="Other"))
        foreign.shares.create(recipient=self.owner.user, role="write")
        self.assertEqual(self.post(scope="vacations.atlas_write"), 403)
        self.assertEqual(self.post(draft=foreign), 404)
        self.draft.shares.create(recipient=self.other, role="read")
        self.assertEqual(self.post(), 409)
        self.assertFalse(Itinerary.objects.exists())

    def test_invalid_dates_and_existing_plan(self):
        self.assertEqual(self.post(end_date="2027-04-30"), 400)
        self.assertEqual(self.post(kind="hotel", check_out="2027-04-30"), 400)
        self.assertFalse(Stage.objects.exists())
        Itinerary.objects.create(draft=self.draft, flight=True, arrival_details="Manual")
        self.assertEqual(self.post(), 409)
        self.assertEqual(Itinerary.objects.get().arrival_details, "Manual")

    def test_linked_trip_is_not_a_private_draft(self):
        source = VacationSource.objects.create(owner=self.owner.user, checksum="own", text="trip")
        self.draft.vacation = Vacation.objects.create(
            source=source, first_line=1, last_line=1, destination="Insel",
        )
        self.draft.save()
        self.assertEqual(self.post(), 409)
        self.assertFalse(Itinerary.objects.exists())

    def test_append_at_maximum_position(self):
        Stage.objects.create(draft=self.draft, title="Last", position=2147483647)
        self.assertEqual(self.post(kind="hotel"), 201)
        self.assertEqual(self.draft.stages.last().title, "Hotel Sonne")
