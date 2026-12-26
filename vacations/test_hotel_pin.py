from decimal import Decimal
from unittest import SkipTest

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account

if not apps.is_installed("vacations"):
    raise SkipTest("Urlaubshistorie ist in diesem Lauf deaktiviert.")

from .models import Accommodation, Vacation, VacationSource


class VacationHotelPinTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = Account.objects.create(user=users.create_user("hotel-pin-owner"))
        cls.other = Account.objects.create(user=users.create_user("hotel-pin-other"))
        source = VacationSource.objects.create(owner=cls.owner.user, title="Reisen", checksum="a" * 64)
        cls.vacation = Vacation.objects.create(source=source, first_line=1, last_line=1, destination="Alpen")
        cls.other_trip = Vacation.objects.create(source=source, first_line=2, last_line=2, destination="Küste")
        cls.url = reverse("vacations:detail", args=[cls.vacation.pk])

    def login(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def setUp(self):
        self.login(self.owner)

    def post_pin(self, **fields):
        return self.client.post(self.url, {"action": "save-hotel", "latitude": "47.5", "longitude": "11.125", **fields})

    def test_create_accommodation_and_stay_without_overwriting_imported_hotel(self):
        self.vacation.hotel = "Eintrag aus der Reisequelle"
        self.vacation.save(update_fields=["hotel"])

        response = self.post_pin(name="Haus am See", location="Uferdorf")
        self.assertRedirects(response, f"{self.url}#reiseorte")
        hotel = self.vacation.stays.get().accommodation
        self.assertEqual(hotel.owner, self.owner.user)
        self.assertEqual((hotel.name, hotel.location), ("Haus am See", "Uferdorf"))
        self.assertEqual((hotel.latitude, hotel.longitude), (Decimal("47.5"), Decimal("11.125")))
        self.vacation.refresh_from_db()
        self.assertEqual(self.vacation.hotel, "Eintrag aus der Reisequelle")

        diagram = self.client.get(self.url).context
        self.assertEqual(diagram["base"], hotel)
        self.assertEqual(diagram["hotel_options"], [hotel])
        self.assertIn({
            "label": "Basislager: Haus am See", "point": [47.5, 11.125], "base": True, "inferred": False,
        }, diagram["markers"])
        self.assertTrue(self.post_pin(name="Haus am See", location="Uferdorf").context["hotel_error"])
        self.assertEqual(self.vacation.stays.count(), 1)

    def test_existing_linked_accommodations_have_distinct_options_and_markers(self):
        first = Accommodation.objects.create(owner=self.owner.user, name="Haus A", location="Dorf")
        second = Accommodation.objects.create(
            owner=self.owner.user, name="Haus B", location="Stadt", latitude=48, longitude=12,
        )
        self.vacation.stays.create(accommodation=first, apartment="Nord")
        self.vacation.stays.create(accommodation=first, apartment="Süd")
        self.vacation.stays.create(accommodation=second)

        self.assertRedirects(self.post_pin(accommodation_id=first.pk), f"{self.url}#reiseorte")
        first.refresh_from_db()
        self.assertEqual((first.latitude, first.longitude), (Decimal("47.5"), Decimal("11.125")))
        context = self.client.get(self.url).context
        self.assertIsNone(context["base"])
        self.assertEqual(context["hotel_options"], [first, second])
        self.assertEqual([marker["point"] for marker in context["markers"] if marker.get("hotel")],
                         [[47.5, 11.125], [48.0, 12.0]])
        self.assertEqual(self.vacation.stays.count(), 3)

    def test_rejects_foreign_or_unlinked_accommodation_and_duplicate_creation(self):
        foreign = Accommodation.objects.create(owner=self.other.user, name="Fremd")
        known = Accommodation.objects.create(owner=self.owner.user, name="Vorhanden", location="Ort")
        self.other_trip.stays.create(accommodation=known)
        # A corrupt cross-owner link must still grant no access to the accommodation.
        self.vacation.stays.create(accommodation=foreign)

        for hotel in (foreign, known):
            with self.subTest(accommodation=hotel.name):
                response = self.post_pin(accommodation_id=hotel.pk)
                self.assertTrue(response.context["hotel_error"])
                self.assertEqual(response.context["hotel_options"], [])
                hotel.refresh_from_db()
                self.assertIsNone(hotel.latitude)

        response = self.post_pin(name=" vorhanden ", location="ORT")
        self.assertIn("bereits gespeichert", response.context["hotel_error"])
        self.assertEqual(Accommodation.objects.filter(owner=self.owner.user).count(), 1)
        self.assertEqual(self.vacation.stays.count(), 1)
        self.login(self.other)
        self.assertEqual(self.post_pin(accommodation_id=foreign.pk).status_code, 404)

    def test_rejects_invalid_coordinates_and_requires_explicit_new_accommodation(self):
        cases = [
            {"latitude": ""}, {"latitude": "90.1"}, {"longitude": "181"},
            {"longitude": "NaN"}, {"longitude": "11.0000001"}, {"name": ""}, {"location": ""},
        ]
        for invalid in cases:
            with self.subTest(fields=invalid):
                fields = {"name": "Hotel", "location": "Ort", **invalid}
                response = self.post_pin(**fields)
                self.assertTrue(response.context["hotel_error"])
                for field, value in invalid.items():
                    self.assertEqual(response.context["hotel_data"][field], value)

        self.assertFalse(Accommodation.objects.exists())
        self.assertFalse(self.vacation.stays.exists())
