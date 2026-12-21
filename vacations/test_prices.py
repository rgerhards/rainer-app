from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from unittest import SkipTest

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase

if not apps.is_installed("vacations"):
    raise SkipTest("Urlaubshistorie ist in diesem Lauf deaktiviert.")

from .models import Accommodation, InvoiceItem, LodgingInvoice, Stay, Vacation, VacationSource
from .prices import item_history, price_history


class PriceHistoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user("erstes-konto")
        cls.other_owner = users.create_user("anderes-konto")
        cls.stay = cls.make_stay(cls.owner, "Am Markt", "MÜNCHEN")

    @staticmethod
    def make_stay(owner, name, location):
        source, _ = VacationSource.objects.get_or_create(owner=owner, checksum="urlaub")
        vacation = Vacation.objects.create(source=source, first_line=1, last_line=1)
        accommodation = Accommodation.objects.create(owner=owner, name=name, location=location)
        return Stay.objects.create(vacation=vacation, accommodation=accommodation)

    @staticmethod
    def invoice(stay, arrival, nights=3, amount=None, currency="EUR"):
        scan = f"{arrival} {currency}".encode()
        return LodgingInvoice.objects.create(
            stay=stay, scan=scan, filename="Rechnung.pdf", checksum=sha256(scan).hexdigest(),
            arrival=arrival, departure=arrival + timedelta(days=nights),
            total=1000, lodging_amount=amount, currency=currency,
        )

    @staticmethod
    def item(invoice, category="tax", unit="person_night", amount="10.00", quantity="2"):
        return InvoiceItem.objects.create(
            invoice=invoice, description="Rechnungsposition", category=category, unit=unit,
            amount=amount, quantity=quantity,
        )

    def test_weights_nights_uses_arrival_year_and_compares_only_same_currency(self):
        stay = self.stay
        self.invoice(stay, date(2022, 4, 1), 2, "120.00")
        self.invoice(stay, date(2022, 7, 1), 8, "800.00")
        self.invoice(stay, date(2022, 8, 1), 4, "400.00", "CHF")
        self.invoice(stay, date(2023, 5, 1), 6)
        self.invoice(stay, date(2024, 12, 31), 2, "230.00")
        self.assertEqual(price_history(stay.accommodation), [
            {"year": 2022, "currency": "CHF", "nights": 4, "rate": Decimal("100.00"), "change": None},
            {"year": 2022, "currency": "EUR", "nights": 10, "rate": Decimal("92.00"), "change": None},
            {"year": 2024, "currency": "EUR", "nights": 2, "rate": Decimal("115.00"), "change": Decimal("25.00")},
        ])

    def test_apartments_separate_prices_but_share_tax(self):
        first = self.stay
        second = Stay.objects.create(vacation=first.vacation, accommodation=first.accommodation, apartment="West")
        for stay, price in ((first, "200"), (second, "160")):
            bill = self.invoice(stay, date(2026, 1, 1), 2, price)
            self.item(bill, category="cleaning", unit="stay", quantity=1, amount=price)
            self.item(bill)
        place = first.accommodation
        self.assertEqual(price_history(place, "West")[0]["rate"], 80)
        self.assertEqual(price_history(place)[0]["rate"], 100)
        cleaning, tax = item_history(place, "West")
        self.assertEqual(cleaning["rate"], 160)
        self.assertEqual(tax["quantity"], 4)

    def test_zero_rate_has_no_following_percentage(self):
        self.invoice(self.stay, date(2022, 4, 1), amount="0.00")
        self.invoice(self.stay, date(2023, 4, 1), amount="120.00")
        rows = price_history(self.stay.accommodation)
        self.assertEqual([row["rate"] for row in rows], [Decimal("0.00"), Decimal("40.00")])
        self.assertEqual([row["change"] for row in rows], [None, None])

    def test_item_history_combines_tax_in_same_location_and_separates_units(self):
        same_place = self.make_stay(self.owner, "Am Bahnhof", "München")
        different_place = self.make_stay(self.owner, "Pension", "Seefeld")
        different_owner = self.make_stay(self.other_owner, "Hotel", "München")
        first = self.invoice(self.stay, date(2022, 1, 1))
        second = self.invoice(same_place, date(2022, 2, 1))
        later = self.invoice(same_place, date(2024, 2, 1))
        self.item(first)
        self.item(first, category="breakfast", unit="piece", amount="15.00", quantity="1.5")
        self.item(first, category="other")
        self.item(second, amount="30.00", quantity="8")
        self.item(second, category="breakfast", unit="piece")
        self.item(later, amount="10.00")
        self.item(later, unit="stay", amount="1.00", quantity="1")
        self.item(self.invoice(different_place, date(2022, 1, 1)))
        self.item(self.invoice(different_owner, date(2022, 1, 1)))

        rows = item_history(self.stay.accommodation)
        self.assertEqual(rows, [
            {
                "year": 2022, "currency": "EUR", "category": "Frühstück", "unit": "Stück",
                "quantity": Decimal("1.5"), "rate": Decimal("10.00"), "change": None,
            },
            {
                "year": 2022, "currency": "EUR", "category": "Kurtaxe", "unit": "Person und Nacht",
                "quantity": Decimal("10"), "rate": Decimal("4.00"), "change": None,
            },
            {
                "year": 2024, "currency": "EUR", "category": "Kurtaxe", "unit": "Person und Nacht",
                "quantity": Decimal("2"), "rate": Decimal("5.00"), "change": Decimal("25.00"),
            },
            {
                "year": 2024, "currency": "EUR", "category": "Kurtaxe", "unit": "Aufenthalt",
                "quantity": Decimal("1"), "rate": Decimal("1.00"), "change": None,
            },
        ])

    def test_omitted_location_keeps_local_taxes_separate(self):
        first = self.make_stay(self.owner, "Am Fluss", "")
        second = self.make_stay(self.owner, "Am See", "")
        self.item(self.invoice(first, date(2022, 1, 1)))
        self.item(self.invoice(second, date(2023, 1, 1)))
        self.assertEqual([row["year"] for row in item_history(first.accommodation)], [2022])

    def test_stay_rejects_another_owners_accommodation(self):
        other = self.make_stay(self.other_owner, "Hotel", "")
        stay = Stay(vacation=self.stay.vacation, accommodation=other.accommodation)
        with self.assertRaises(ValidationError) as error:
            stay.full_clean()
        self.assertIn("accommodation", error.exception.message_dict)
