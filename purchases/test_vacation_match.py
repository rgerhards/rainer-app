from datetime import date

from django.contrib.auth import get_user_model
from core.tests.profiles import full_account
from django.test import TestCase

from vacations.models import Vacation, VacationSource

from .services import import_scanned_receipt, reparse_receipt
from .test_sport_woell import SPORT_WOELL_TEXT


class VacationMatchTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("test-buyer")
        full_account(user=self.owner)
        self.source = VacationSource.objects.create(owner=self.owner)
        self.day = date(2025, 2, 7)

    def trip(self, source, status=Vacation.Status.CONFIRMED):
        return Vacation.objects.create(
            source=source, first_line=1, last_line=1, start_date=self.day, end_date=self.day, status=status,
        )

    def scan(self):
        return import_scanned_receipt(self.owner, "scan.txt", SPORT_WOELL_TEXT, "sample")[0]

    def test_only_own_confirmed_trip_and_no_reassignment_after_removal(self):
        other = get_user_model().objects.create_user("another-buyer")
        self.trip(VacationSource.objects.create(owner=other))
        self.trip(self.source, Vacation.Status.PENDING)
        trip = self.trip(self.source)
        receipt = self.scan()
        self.assertEqual(receipt.vacation, trip)
        receipt.vacation = None
        receipt.comment = "Garantie"
        receipt.is_warranty = True
        receipt.save()
        updated = reparse_receipt(receipt)
        self.assertIsNone(updated.vacation)
        self.assertEqual(updated.comment, "Garantie")
        self.assertTrue(updated.is_warranty)

    def test_overlapping_trips(self):
        self.trip(self.source)
        self.trip(self.source)
        self.assertIsNone(self.scan().vacation)
