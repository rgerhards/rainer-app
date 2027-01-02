from datetime import date
from decimal import Decimal
from hashlib import sha256
from importlib import import_module
from unittest import skipUnless
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core.tests.profiles import full_account
from vacations.models import Vacation, VacationSource

from .models import GmailConnection, PaybackMessage, Product, Receipt, ReceiptLine
from .services import import_scanned_receipt
from .tests import EDEKA_REFUND_TEXT, EDEKA_TEXT, SECOND_TEXT


class PurchasesViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user("einkaeufer")
        cls.other_owner = users.create_user("anderes_konto")
        cls.account = full_account(user=cls.owner)
        cls.product = Product.objects.create(owner=cls.owner, name="Naturjoghurt")
        cls.other_product = Product.objects.create(owner=cls.other_owner, name="Privater Artikel")
        cls.older = cls.receipt(cls.owner, date(2026, 11, 24), "1.99", "1001")
        cls.newer = cls.receipt(cls.owner, date(2026, 12, 4), "1.99", "1002")
        cls.open_receipt = cls.receipt(cls.owner, None, "99.99", "1003", Receipt.Status.REVIEW, merchant="")
        cls.other_receipt = cls.receipt(cls.other_owner, date(2026, 12, 4), "59.99", "1004")
        cls.older_line = cls.product_line(cls.older, cls.product, 500)
        cls.newer_line = cls.product_line(cls.newer, cls.product, 450)
        cls.private_line = cls.product_line(cls.other_receipt, cls.other_product, 450)

    @staticmethod
    def receipt(owner, purchased, total, number, status=Receipt.Status.CONFIRMED, *,
                merchant=Receipt.Merchant.NETTO):
        data = f"%PDF-1.4 {number}".encode()
        return Receipt.objects.create(
            owner=owner, purchase_date=purchased, total=Decimal(total), status=status, merchant=merchant,
            receipt_number=number, filename="beleg.pdf", pdf=data,
            content_hash=sha256(data).hexdigest(),
        )

    @staticmethod
    def product_line(receipt, product, size):
        return ReceiptLine.objects.create(
            receipt=receipt, position=1, kind=ReceiptLine.Kind.PRODUCT,
            description="Naturjoghurt", amount=Decimal("1.99"), quantity=1, quantity_unit="St",
            pack_size=size, pack_unit="g" if size else "", product=product, source_text="Naturjoghurt",
        )

    def test_latest_payback_message_across_sources(self):
        from datetime import timedelta
        from django.utils import timezone

        now = timezone.now()
        url = reverse("purchases:overview")
        PaybackMessage.objects.create(owner=self.other_owner, message_id="abc", received_at=now, points=999)
        response = self.client.get(url)
        self.assertNotIn("payback_points", response.context)
        self.assertNotContains(response, "999 Punkte")
        PaybackMessage.objects.create(owner=self.owner, message_id="abc", received_at=now, points=14)
        self.assertContains(self.client.get(url), "14 Punkte (0,14 €)")
        connection = GmailConnection.objects.create(
            owner=self.owner, mailbox="example@example.invalid", encrypted_credentials=b"placeholder",
            payback_points=25, payback_received=now - timedelta(days=1),
        )
        self.assertContains(self.client.get(url), "14 Punkte (0,14 €)")
        connection.payback_points = 0
        connection.payback_received = now + timedelta(days=1)
        connection.save()
        self.assertContains(self.client.get(url), "0 Punkte (0,00 €)")

    def test_payback_is_private_and_shown_in_euros(self):
        from django.utils import timezone

        connection = GmailConnection.objects.create(
            owner=self.other_owner, mailbox="example@example.invalid", encrypted_credentials=b"placeholder",
            payback_points=14, payback_received=timezone.now(),
        )
        response = self.client.get(reverse("purchases:overview"))
        self.assertNotIn("payback_points", response.context)
        self.assertNotContains(response, "14 Punkte")
        connection.owner = self.owner
        connection.save()
        self.assertContains(self.client.get(reverse("purchases:overview")), "14 Punkte (0,14 €)")

    def setUp(self):
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()

    def test_receipt_comment_can_be_saved_and_cleared(self):
        detail = reverse("purchases:detail", args=[self.newer.pk])
        comment = "Erste Zeile\n<script>Zweite Zeile</script>"
        response = self.client.post(detail, {"monat": "2026-12", "comment": comment}, follow=True)
        self.assertContains(response, "Belegnotizen gespeichert.")
        self.assertContains(response, "&lt;script&gt;Zweite Zeile&lt;/script&gt;")
        self.assertNotContains(response, "<script>Zweite Zeile</script>")
        self.newer.refresh_from_db()
        self.assertEqual(self.newer.comment, comment)
        self.assertEqual(bytes(self.newer.pdf), b"%PDF-1.4 1002")
        self.assertTrue(self.newer.lines.filter(pk=self.newer_line.pk).exists())
        self.assertRedirects(
            self.client.post(detail, {"monat": "2026-12", "comment": ""}), detail + "?monat=2026-12#beleg",
        )
        self.newer.refresh_from_db()
        self.assertEqual(self.newer.comment, "")

    def test_receipt_can_be_marked_as_warranty_receipt_and_unmarked(self):
        detail = reverse("purchases:detail", args=[self.newer.pk])
        initial = self.client.get(detail)
        self.assertFalse(initial.context["notes_form"]["is_warranty"].value())
        self.assertNotContains(initial, "<strong>Garantiebeleg</strong>", html=True)

        marked = self.client.post(
            detail, {"monat": "2026-12", "is_warranty": "on", "comment": "Kaufdatum belegt"}, follow=True,
        )
        self.newer.refresh_from_db()
        self.assertTrue(self.newer.is_warranty)
        self.assertEqual(self.newer.comment, "Kaufdatum belegt")
        self.assertTrue(marked.context["notes_form"]["is_warranty"].value())
        self.assertContains(marked, "Netto Marken-Discount · Bestätigt · Garantiebeleg", count=1)
        self.assertContains(marked, "<strong>Garantiebeleg</strong>", html=True)

        unmarked = self.client.post(
            detail, {"monat": "2026-12", "comment": "Kaufdatum belegt"}, follow=True,
        )
        self.newer.refresh_from_db()
        self.assertFalse(self.newer.is_warranty)
        self.assertEqual(self.newer.comment, "Kaufdatum belegt")
        self.assertNotContains(unmarked, "Bestätigt · Garantiebeleg")
        self.assertNotContains(unmarked, "<strong>Garantiebeleg</strong>", html=True)

    @skipUnless("vacations" in settings.APP_MODULES, "Urlaubshistorie ist deaktiviert.")
    def test_receipt_vacation_assignment_requires_both_records_to_belong_to_owner(self):
        own_source = VacationSource.objects.create(owner=self.owner, title="Quelle", checksum="a" * 64)
        private_source = VacationSource.objects.create(owner=self.other_owner, title="Quelle", checksum="b" * 64)
        own = Vacation.objects.create(source=own_source, first_line=1, last_line=1, destination="Eigene Reise")
        private = Vacation.objects.create(
            source=private_source, first_line=1, last_line=1, destination="Vertrauliche Reise",
        )
        detail = reverse("purchases:detail", args=[self.newer.pk])
        private_detail = reverse("purchases:detail", args=[self.other_receipt.pk])
        self.assertEqual(self.client.get(private_detail).status_code, 404)
        self.assertEqual(self.client.post(private_detail, {"vacation": own.pk}).status_code, 404)
        response = self.client.get(detail)
        self.assertContains(response, "Eigene Reise")
        self.assertNotContains(response, "Vertrauliche Reise")
        self.client.post(detail, {"vacation": own.pk, "comment": "Frühstück"})
        self.newer.refresh_from_db()
        self.assertEqual(self.newer.vacation, own)
        response = self.client.post(detail, {"vacation": private.pk, "comment": "Nicht speichern"})
        self.assertContains(response, "Wähle einen Urlaub aus der Liste.")
        self.newer.refresh_from_db()
        self.assertEqual(self.newer.vacation, own)
        self.assertEqual(self.newer.comment, "Frühstück")
        self.client.post(detail, {"vacation": "", "comment": "Frühstück"})
        self.newer.refresh_from_db()
        self.assertIsNone(self.newer.vacation)
        self.assertEqual(self.newer.comment, "Frühstück")

    def test_month_sums_only_confirmed_owned_receipts_and_lists_review(self):
        response = self.client.get(reverse("purchases:overview"), {"monat": "2026-12", "haendler": "alle"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["summary"]["amount"], Decimal("1.99"))
        self.assertEqual(response.context["summary"]["count"], 1)
        self.assertEqual(response.context["review_count"], 1)
        self.assertEqual(
            {row["receipt"].pk for row in response.context["receipt_rows"]},
            {self.newer.pk, self.open_receipt.pk},
        )
        self.assertContains(response, "1,99 €")
        self.assertNotContains(response, "59,99 €")

    def test_reparse_unsupported_restaurant_preserves_manually_recorded_receipt(self):
        receipt, _ = import_scanned_receipt(
            self.owner, "restaurant.pdf", "Bistro Musterplatz\nMittagstisch 18,50\nGesamt 18,50", "restaurant",
            b"%PDF-1.4 synthetic restaurant scan",
        )
        receipt.purchase_date = date(2026, 12, 4)
        receipt.total = Decimal("18.50")
        receipt.status = Receipt.Status.CONFIRMED
        receipt.review_reason = "Position und Betrag am Original geprüft."
        receipt.save(update_fields=["purchase_date", "total", "status", "review_reason"])
        ReceiptLine.objects.create(
            receipt=receipt, position=1, kind=ReceiptLine.Kind.PRODUCT, description="Mittagstisch",
            amount=receipt.total, quantity=1, quantity_unit="St", source_text="Mittagstisch 18,50",
        )
        saved_receipt = Receipt.objects.values().get(pk=receipt.pk)
        saved_lines = list(receipt.lines.values())

        response = self.client.post(
            reverse("purchases:reparse", args=[receipt.pk]), {"monat": "2026-12", "haendler": "alle"}, follow=True,
        )

        self.assertContains(response, "Der Beleg konnte nicht sicher neu ausgewertet werden.")
        self.assertContains(response, "Die gespeicherten Daten bleiben erhalten.")
        self.assertNotContains(response, "Kassenbon erneut ausgewertet.")
        self.assertEqual(Receipt.objects.values().get(pk=receipt.pk), saved_receipt)
        self.assertEqual(list(receipt.lines.values()), saved_lines)

    def test_empty_month_shows_missing_data_without_imputing_zero_amount(self):
        response = self.client.get(reverse("purchases:overview"), {"monat": "2025-02"})
        self.assertEqual(response.context["period_total"], "—")
        self.assertContains(response, "Keine bestätigten Belege erfasst")

    def test_receipt_shows_allocated_discount_once_and_uses_undiscounted_prices_for_history(self):
        text = SECOND_TEXT.replace(
            "SUMME [1]                          1,99", "GRATIS -1,99 B\nMusterware 0,50 B\nRabatt -0,15\nSUMME 0,35",
        )
        receipt, _ = import_scanned_receipt(self.owner, "scan.txt", text, "discount-example")
        self.assertTrue(receipt.reconciled)
        main, discount, _, basket_discount = receipt.lines.all()
        main.product = self.product
        main.save(update_fields=["product"])
        for historical in (False, True):
            with self.subTest(historical=historical):
                if historical:
                    ReceiptLine.objects.filter(pk=main.pk).update(discounted=False, discount_amount=0)
                    ReceiptLine.objects.filter(pk=discount.pk).update(kind=ReceiptLine.Kind.RETURN)
                response = self.client.get(reverse("purchases:overview"), {"monat": "2026-12", "beleg": receipt.pk})
                first, _, basket = response.context["selected_rows"]
                self.assertEqual(first["amount"], "1,99 €")
                self.assertEqual(first["paid"], "0,00 €")
                self.assertEqual(first["discounts"], [{"id": discount.pk, "description": "GRATIS", "amount": "-1,99 €"}])
                self.assertEqual(basket["line"].pk, basket_discount.pk)
                self.assertEqual(basket["amount"], "-0,15 €")
                self.assertContains(response, "Normalpreis laut Bon · 1,99 €")
                self.assertContains(response, "Rabatt · GRATIS", count=1)
                self.assertContains(response, "Zahlpreis")
                self.assertEqual(response.context["selected_amount"], "0,35 €")

                prices = self.client.get(reverse("purchases:prices"))
                price = next(row for row in prices.context["rows"] if row["product"] == self.product)
                self.assertEqual(price["price"].quantize(Decimal("0.01")), Decimal("4.42"))
                self.assertEqual(price["change"].quantize(Decimal("0.1")), Decimal("11.1"))
                history = self.client.get(reverse("purchases:product", args=[self.product.pk]))
                self.assertEqual(history.context["observations"][0]["per_pack"], "1,99 €")
                self.assertEqual(history.context["observations"][0]["per_unit"], "4,42 €")
                self.assertEqual(history.context["change"], "+11,1 %")

    def test_receipt_list_and_detail_show_merchant_and_observed_sender(self):
        sender = "info@kundenkonto.netto-online.de"
        Receipt.objects.filter(pk=self.newer.pk).update(
            merchant=Receipt.Merchant.NETTO,
            merchant_source=Receipt.ParseSource.ASSISTED,
            gmail_sender=sender,
            has_pdf=False,
        )
        response = self.client.get(
            reverse("purchases:overview"), {"monat": "2026-12", "beleg": self.newer.pk, "haendler": "alle"},
        )
        self.assertContains(response, "Netto Marken-Discount · Bestätigt")
        self.assertContains(response, "Netto Marken-Discount · Bereitgestellter Bontext")
        self.assertContains(response, f"Gmail-Absender laut From-Kopfzeile · {sender}")
        self.assertContains(response, "Händler offen · Zu prüfen")

    def test_month_excludes_deposits_and_keeps_discounts_product_returns_and_original_totals(self):
        discounted = EDEKA_TEXT.replace(
            "Posten: 6", "Rabatt: Naturjoghurt 500g -0,20\nMehrwegpfand 1,50 A\nPosten: 8",
        ).replace("3,12", "4,42")
        purchase, _ = import_scanned_receipt(self.owner, "scan.txt", discounted, "sample-purchase")
        refund, _ = import_scanned_receipt(self.owner, "scan.txt", EDEKA_REFUND_TEXT, "sample-refund")
        self.assertTrue(purchase.reconciled)
        self.assertTrue(refund.reconciled)
        self.open_receipt.lines.create(
            position=1, kind=ReceiptLine.Kind.DEPOSIT, description="Pfand", amount=Decimal("99.99"),
        )
        self.other_receipt.lines.create(
            position=2, kind=ReceiptLine.Kind.DEPOSIT, description="Pfand", amount=Decimal("59.99"),
        )
        response = self.client.get(
            reverse("purchases:overview"), {"monat": "2026-12", "beleg": refund.pk, "haendler": "alle"},
        )
        self.assertEqual(response.context["summary"]["amount"], Decimal("7.16"))
        self.assertEqual(response.context["summary"]["deposit_paid"], Decimal("1.75"))
        self.assertEqual(response.context["summary"]["deposit_refunded"], Decimal("5.00"))
        self.assertEqual(response.context["summary"]["count"], 3)
        self.assertEqual(response.context["selected_amount"], "-2,50 €")
        self.assertEqual(
            {row["receipt"].pk: row["amount"] for row in response.context["receipt_rows"]}[purchase.pk], "4,42 €",
        )
        chart_months, chart_weeks = response.context["spending_charts"]
        for chart in (chart_months, chart_weeks):
            self.assertEqual(chart["bars"][0]["value"], "7,16 €")
            self.assertEqual(chart["bars"][0]["deposit_paid"], "1,75 €")
            self.assertEqual(chart["bars"][0]["deposit_refunded"], "5,00 €")
        self.assertContains(response, "EDEKA · Gescannter Kassenbon")
        self.assertContains(response, "E-Center Beispielmarkt, Musterweg 99, 12345 Musterstadt")
        self.assertContains(response, "Pfanderstattung")
        self.assertContains(response, "Pfand zurückerhalten")

        years = self.client.get(reverse("purchases:overview"), {"von": "2024-01", "bis": "2026-12"})
        year = years.context["yearly_spending"][-1]
        self.assertEqual(year["value"], "9,15 €")
        self.assertEqual(year["paid_value"], "1,75 €")
        self.assertEqual(year["refunded_value"], "5,00 €")

    def test_existing_crate_deposit_classification_preserves_receipt_data(self):
        crate, other_merchant = [
            self.receipt(self.owner, date(2026, 12, 4), "6.60", number, merchant=merchant)
            for number, merchant in (("3901", Receipt.Merchant.NETTO), ("3902", Receipt.Merchant.EDEKA))
        ]
        label = "Traeg.voll 12x0,7/0,75l"
        for receipt in (crate, other_merchant):
            receipt.lines.create(
                position=1, kind=ReceiptLine.Kind.PRODUCT, description=label,
                amount=Decimal("6.60"), source_text=f"{label} 6,60 A",
            )
        historical_apps = MigrationExecutor(connection).loader.project_state(
            [("purchases", "0007_aldi_sued_merchant")],
        ).apps
        migration = import_module("purchases.migrations.0008_classify_netto_crate_deposits")
        migration.classify_netto_crate_deposits(historical_apps, connection.schema_editor())

        updated = crate.lines.get()
        self.assertEqual(updated.kind, ReceiptLine.Kind.DEPOSIT)
        self.assertEqual(updated.amount, Decimal("6.60"))
        self.assertEqual(updated.source_text, f"{label} 6,60 A")
        self.assertEqual(other_merchant.lines.get().kind, ReceiptLine.Kind.PRODUCT)
        crate.refresh_from_db()
        self.assertEqual(crate.total, Decimal("6.60"))
        self.assertEqual(bytes(crate.pdf), b"%PDF-1.4 3901")
        self.assertTrue(crate.reconciled)

        response = self.client.get(reverse("purchases:overview"), {"monat": "2026-12", "haendler": "netto"})
        self.assertEqual(response.context["period_total"], "1,99 €")
        self.assertEqual(response.context["period_deposit_paid"], "6,60 €")

    def test_merchant_filter_is_shared_by_spending_receipts_and_product_views(self):
        edeka = self.receipt(self.owner, date(2026, 12, 3), "2.99", "3001", merchant=Receipt.Merchant.EDEKA)
        unknown = self.receipt(self.owner, date(2026, 12, 2), "9.99", "3002", merchant="")
        self.product_line(edeka, self.product, 500)
        self.product_line(unknown, self.product, 500)
        overview = reverse("purchases:overview")
        prices = reverse("purchases:prices")
        product = reverse("purchases:product", args=[self.product.pk])

        with patch("purchases.views.timezone.localdate", return_value=date(2026, 12, 5)):
            initial = self.client.get(overview, {"monat": "2026-12"})
            self.assertEqual(initial.context["merchant_filter"], "netto")
            self.assertEqual(initial.context["summary"]["amount"], Decimal("1.99"))
            all_receipts = self.client.get(overview, {"monat": "2026-12", "haendler": "alle"})
            self.assertEqual(all_receipts.context["summary"]["amount"], Decimal("14.97"))
            self.assertEqual(all_receipts.context["review_count"], 1)

            netto = self.client.get(overview, {"monat": "2026-12", "haendler": "netto"})
            self.assertEqual(netto.context["summary"]["amount"], Decimal("1.99"))
            self.assertEqual(netto.context["review_count"], 0)
            self.assertEqual(netto.context["spending_charts"][0]["bars"][-1]["value"], "1,99 €")
            self.assertEqual(netto.context["spending_charts"][1]["bars"][0]["value"], "1,99 €")
            self.assertEqual(self.client.get(prices).context["rows"][0]["count"], 2)

            history = self.client.get(product)
            self.assertEqual(len(history.context["chart"]), 2)
            self.assertEqual(history.context["change"], "+11,1 %")

            other_history = self.client.get(product, {"haendler": "andere"})
            self.assertEqual([row["line"].receipt_id for row in other_history.context["observations"]], [edeka.pk])
            self.assertEqual(len(other_history.context["chart"]), 1)
            self.assertEqual(self.client.get(prices).context["rows"][0]["merchants"], ["EDEKA"])

            other = self.client.get(overview, {"monat": "2026-12", "beleg": self.newer.pk})
            self.assertEqual(other.context["selected"].pk, edeka.pk)
            self.assertEqual(other.context["summary"]["amount"], Decimal("2.99"))
            self.assertEqual(other.context["spending_charts"][0]["bars"][-1]["value"], "2,99 €")
            self.assertEqual([row["receipt"].pk for row in other.context["receipt_rows"]], [edeka.pk])

            self.assertEqual(self.client.get(prices, {"haendler": "alle"}).context["rows"][0]["count"], 4)
            self.assertEqual(
                self.client.get(overview, {"monat": "2026-12"}).context["merchant_filter"], "alle",
            )

    def test_aldi_filter_scopes_receipts_and_prices_until_user_changes_it(self):
        aldi = self.receipt(self.owner, date(2026, 12, 3), "2.99", "3001", merchant=Receipt.Merchant.ALDI_SUED)
        self.product_line(aldi, self.product, 500)
        overview = reverse("purchases:overview")
        response = self.client.get(overview, {"monat": "2026-12", "haendler": "aldi_sued"})
        self.assertEqual(response.context["summary"]["amount"], Decimal("2.99"))
        self.assertEqual([row["receipt"].pk for row in response.context["receipt_rows"]], [aldi.pk])
        self.assertContains(response, "Nur ALDI SÜD")
        prices = self.client.get(reverse("purchases:prices"))
        self.assertEqual(prices.context["rows"][0]["merchants"], ["ALDI SÜD"])
        response = self.client.get(overview, {"monat": "2026-12", "haendler": "unbekannt"})
        self.assertEqual(response.context["merchant_filter"], "aldi_sued")

    def test_inclusive_range_navigates_across_years_and_keeps_merchant_filter(self):
        edeka = Receipt.Merchant.EDEKA
        start = self.receipt(self.owner, date(2026, 12, 1), "3.75", "4001", merchant=edeka)
        end = self.receipt(self.owner, date(2027, 1, 31), "-1.25", "4002", merchant=edeka)
        self.receipt(self.owner, date(2026, 11, 30), "50.00", "4003", merchant=edeka)
        self.receipt(self.owner, date(2027, 2, 1), "50.00", "4004", merchant=edeka)
        review = self.receipt(
            self.owner, date(2027, 1, 15), "77.00", "4005", Receipt.Status.REVIEW, merchant=edeka,
        )
        overview = reverse("purchases:overview")
        response = self.client.get(overview, {"von": "2026-12", "bis": "2027-01", "haendler": "andere"})
        self.assertEqual(response.context["summary"]["amount"], Decimal("2.50"))
        self.assertEqual(response.context["summary"]["count"], 2)
        self.assertEqual(response.context["review_count"], 1)
        self.assertEqual(response.context["prev_url"], f"{overview}?von=2026-10&bis=2026-11")
        self.assertEqual(response.context["next_url"], f"{overview}?von=2027-02&bis=2027-03")
        self.assertEqual(
            [bar["value"] for bar in response.context["spending_charts"][0]["bars"]], ["3,75 €", "-1,25 €"],
        )
        rows = response.context["receipt_rows"]
        self.assertEqual([row["receipt"].pk for row in rows], [end.pk, review.pk, start.pk])
        selected = self.client.get(rows[-1]["url"])
        self.assertEqual(selected.context["selected"].pk, start.pk)
        self.assertEqual(selected.context["merchant_filter"], "andere")
        outside = self.client.get(overview, {"von": "2026-12", "bis": "2027-01", "beleg": self.older.pk})
        self.assertEqual(outside.context["selected"].pk, end.pk)

    def test_calendar_year_and_long_ranges_have_scoped_aggregations(self):
        self.receipt(self.owner, date(2025, 12, 31), "30.00", "5001")
        self.receipt(self.owner, date(2026, 1, 1), "5.00", "5002")
        self.receipt(self.owner, date(2026, 12, 31), "7.00", "5003")
        self.receipt(self.owner, date(2027, 1, 1), "40.00", "5004")
        overview = reverse("purchases:overview")
        response = self.client.get(overview, {"jahr": "2026"})
        self.assertEqual(response.context["summary"]["amount"], Decimal("15.98"))
        self.assertEqual(response.context["summary"]["count"], 4)
        self.assertEqual(response.context["prev_url"], f"{overview}?jahr=2025")
        self.assertEqual(response.context["next_url"], f"{overview}?jahr=2027")
        self.assertContains(response, "Kalenderjahr 2026")
        self.assertEqual(len(response.context["spending_charts"][0]["bars"]), 12)

        long_range = self.client.get(overview, {"von": "0001-01", "bis": "9999-12"})
        self.assertEqual(long_range.context["summary"]["amount"], Decimal("85.98"))
        self.assertEqual(
            [(row["year"], row["amount"]) for row in long_range.context["yearly_spending"]],
            [(2025, Decimal("30.00")), (2026, Decimal("15.98")), (2027, Decimal("40.00"))],
        )
        self.assertContains(long_range, "Ausgaben nach Kalenderjahr")

    def test_overview_reuses_grouped_spending_for_summary(self):
        earliest = self.receipt(self.owner, date(2025, 12, 31), "3.00", "5101")
        for position, amount in enumerate(("1.00", "0.25", "-0.40"), start=1):
            earliest.lines.create(
                position=position, kind=ReceiptLine.Kind.DEPOSIT, description="Pfand", amount=Decimal(amount),
            )
        latest = self.receipt(self.owner, date(2026, 12, 31), "0.00", "5102")
        Receipt.objects.filter(pk=latest.pk).update(total=None)
        overview = reverse("purchases:overview")

        for start_month in ("2025-12", "2024-01"):
            with self.subTest(start_month=start_month):
                with CaptureQueriesContext(connection) as queries:
                    response = self.client.get(overview, {"von": start_month, "bis": "2026-12"})
                spending_queries = [query for query in queries if 'AS "deposit_paid"' in query["sql"]]
                self.assertEqual(len(spending_queries), 1)
                self.assertEqual(response.context["summary"], {
                    "receipt_total": Decimal("6.98"),
                    "deposit_paid": Decimal("1.25"),
                    "deposit_refunded": Decimal("0.40"),
                    "amount": Decimal("6.13"),
                    "count": 4,
                    "first": earliest.purchase_date,
                    "last": latest.purchase_date,
                })

    def test_invalid_period_shows_feedback_and_uses_current_month(self):
        overview = reverse("purchases:overview")
        with patch("purchases.views.timezone.localdate", return_value=date(2026, 12, 5)):
            for params in ({"von": "2026-12", "bis": "2026-01"}, {"jahr": "99999"}, {"monat": "0000-12"}):
                with self.subTest(params=params):
                    response = self.client.get(overview, params)
                    self.assertTrue(response.context["period_error"])
                    self.assertEqual(response.context["period"].fields, {"monat": "2026-12"})
                    self.assertEqual(response.context["summary"]["amount"], Decimal("1.99"))

    def test_return_to_current_month_clears_period_and_retains_merchant(self):
        overview = reverse("purchases:overview")
        link = f'<a class="button secondary" href="{overview}">Aktueller Monat</a>'
        with patch("purchases.views.timezone.localdate", return_value=date(2026, 12, 5)):
            for selection in ({"von": "2026-10", "bis": "2026-11"}, {"jahr": "2025"}, {"monat": "2026-10"}):
                with self.subTest(selection=selection):
                    response = self.client.get(overview, {**selection, "haendler": "netto"})
                    self.assertContains(response, link, html=True)
                    current = self.client.get(overview)
                    self.assertEqual(current.context["period"].fields, {"monat": "2026-12"})
                    self.assertEqual(current.context["merchant_filter"], "netto")
                    self.assertNotContains(current, "Aktueller Monat")

    def test_inactive_single_month_and_year_can_submit_prefilled_values(self):
        overview = reverse("purchases:overview")
        period = self.client.get(overview, {"von": "2025-11", "bis": "2025-12"})
        self.assertContains(period, 'data-period-switch="month"')
        self.assertContains(period, 'data-period-switch="year"')
        self.assertContains(period, 'name="monat" value="2025-11"')
        self.assertContains(period, 'name="jahr" value="2025"')

        month = self.client.get(overview, {"monat": "2025-11"})
        self.assertEqual(month.context["period"].mode, "month")
        self.assertNotContains(month, 'data-period-switch="month"')
        self.assertContains(month, 'data-period-switch="year"')

        year = self.client.get(overview, {"jahr": "2025"})
        self.assertEqual(year.context["period"].mode, "year")
        self.assertContains(year, 'data-period-switch="month"')
        self.assertNotContains(year, 'data-period-switch="year"')

    def test_pagination_keeps_the_year_and_totals(self):
        for offset in range(50):
            self.receipt(self.owner, date(2026, 1, 1), "0.01", str(6000 + offset))
        overview = reverse("purchases:overview")
        first = self.client.get(overview, {"jahr": "2026", "haendler": "alle"})
        self.assertEqual(first.context["summary"]["count"], 52)
        self.assertEqual(len(first.context["receipt_rows"]), 50)
        self.assertEqual(first.context["next_page"], f"{overview}?jahr=2026&seite=2#belege")
        second = self.client.get(first.context["next_page"])
        self.assertEqual(second.context["summary"]["amount"], Decimal("4.48"))
        self.assertEqual(len(second.context["receipt_rows"]), 3)
        self.assertEqual(second.context["receipt_rows"][-1]["receipt"].pk, self.open_receipt.pk)
        self.assertIn("jahr=2026", second.context["receipt_rows"][-1]["url"])

    def test_product_and_price_index_links_keep_the_overview_period(self):
        overview = reverse("purchases:overview")
        response = self.client.get(overview, {"jahr": "2026", "beleg": self.newer.pk})
        product = self.client.get(response.context["selected_rows"][0]["product_url"])
        self.assertEqual(product.context["back_url"], f"{overview}?jahr=2026&beleg={self.newer.pk}#beleg")
        prices = self.client.get(response.context["prices_url"])
        self.assertEqual(prices.context["back_url"], f"{overview}?jahr=2026&beleg={self.newer.pk}")
        self.assertIn(f"jahr=2026&beleg={self.newer.pk}", prices.context["rows"][0]["url"])

    def test_product_catalog_is_rendered_once_with_a_link_to_the_complete_form(self):
        tea = Product.objects.create(owner=self.owner, name="Tee", variant="Schwarz")
        tea_line = self.newer.lines.create(
            position=2, kind=ReceiptLine.Kind.PRODUCT, description="Tee", amount=Decimal("3.00"), product=tea,
        )
        deposit = self.newer.lines.create(
            position=3, kind=ReceiptLine.Kind.DEPOSIT, description="Pfand", amount=Decimal("0.25"),
        )
        overview = reverse("purchases:overview")
        params = {"monat": "2026-12", "beleg": self.newer.pk}
        response = self.client.get(overview, params)
        yogurt_row, tea_row, deposit_row = response.context["selected_rows"]
        self.assertContains(response, f'<option value="{tea.pk}">Tee · Schwarz</option>', count=1)
        self.assertContains(response, f'<option value="{self.product.pk}">Naturjoghurt</option>', count=1)
        self.assertContains(response, f'data-current-product="{tea.pk}"', count=1)
        self.assertContains(response, f'data-current-product="{self.product.pk}"', count=1)
        self.assertNotContains(response, "Privater Artikel")
        self.assertEqual(deposit_row["assignment_url"], "")
        self.assertEqual(
            tea_row["assignment_url"],
            f"{overview}?monat=2026-12&beleg={self.newer.pk}&zuordnen={tea_line.pk}#position-{tea_line.pk}",
        )

        fallback = self.client.get(tea_row["assignment_url"])
        self.assertEqual(fallback.context["assignment_id"], tea_line.pk)
        self.assertContains(fallback, '<details class="map-product" open>', count=1)
        self.assertContains(fallback, 'class="mapping-form"', count=1)
        self.assertContains(fallback, f'<option value="{tea.pk}" selected>Tee · Schwarz</option>', count=1)
        self.assertContains(fallback, f'<option value="{self.product.pk}">Naturjoghurt</option>', count=1)
        self.assertNotContains(fallback, "purchase-product-options")
        self.assertNotContains(fallback, "Privater Artikel")
        self.assertContains(fallback, f'href="{yogurt_row["assignment_url"].replace("&", "&amp;")}"')

        for unrelated_line in (deposit, self.older_line, self.private_line):
            with self.subTest(position=unrelated_line.pk):
                unrelated = self.client.get(overview, {**params, "zuordnen": unrelated_line.pk})
                self.assertIsNone(unrelated.context["assignment_id"])

    def test_missing_product_selection_keeps_assignment_but_explicit_empty_selection_clears_it(self):
        url = reverse("purchases:map_product", args=[self.newer_line.pk])
        self.client.post(url, {"monat": "2026-12"})
        self.newer_line.refresh_from_db()
        self.assertEqual(self.newer_line.product_id, self.product.pk)

        self.client.post(url, {"monat": "2026-12", "product": ""})
        self.newer_line.refresh_from_db()
        self.assertIsNone(self.newer_line.product_id)

    def test_shrinkflation_preserves_return_selection_and_receipt_links(self):
        response = self.client.get(
            reverse("purchases:product", args=[self.product.pk]),
            {"monat": "2026-12", "beleg": self.newer.pk},
        )
        self.assertEqual(response.context["change"], "+11,1 %")
        self.assertEqual(response.context["latest"], "4,42 €")
        self.assertEqual(response.context["unit"], "kg")
        self.assertContains(response, "3,98 €")
        self.assertContains(
            response, f"monat=2026-12&amp;beleg={self.newer.pk}#beleg",
        )
        self.assertContains(
            response, f"monat=2026-11&amp;beleg={self.older.pk}#beleg",
        )

    def test_unknown_pack_size_disables_comparison_and_keeps_observations(self):
        ReceiptLine.objects.filter(pk=self.newer_line.pk).update(pack_size=None, pack_unit="")
        response = self.client.get(reverse("purchases:product", args=[self.product.pk]))
        self.assertEqual(response.context["change"], "")
        self.assertEqual(response.context["chart"], [])
        self.assertEqual(len(response.context["observations"]), 2)
        self.assertContains(response, "Vergleichbare Beobachtungen fehlen")

    def test_foreign_data_returns_404_for_direct_view_download_and_post(self):
        overview = reverse("purchases:overview")
        self.assertEqual(self.client.get(overview, {"beleg": self.other_receipt.pk}).status_code, 404)
        for name, pk in (("download", self.other_receipt.pk), ("product", self.other_product.pk)):
            self.assertEqual(self.client.get(reverse(f"purchases:{name}", args=[pk])).status_code, 404)
        for name, pk in (("reparse", self.other_receipt.pk), ("map_product", self.private_line.pk)):
            self.assertEqual(self.client.post(reverse(f"purchases:{name}", args=[pk])).status_code, 404)
        response = self.client.post(
            reverse("purchases:map_product", args=[self.newer_line.pk]), {"product": self.other_product.pk},
        )
        self.assertEqual(response.status_code, 404)
        self.newer_line.refresh_from_db()
        self.assertEqual(self.newer_line.product, self.product)

    def test_download_is_authenticated_attachment_and_post_required_for_mutations(self):
        download_url = reverse("purchases:download", args=[self.newer.pk])
        response = self.client.get(download_url)
        self.assertEqual(response.headers["Content-Type"], "application/pdf")
        self.assertIn("attachment", response.headers["Content-Disposition"])
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(self.client.get(reverse("purchases:upload")).status_code, 405)
        self.assertEqual(
            self.client.get(reverse("purchases:map_product", args=[self.newer_line.pk])).status_code,
            405,
        )
        self.client.logout()
        self.assertRedirects(self.client.get(download_url), reverse("accounts:login"))

    @patch("purchases.views.import_receipt")
    def test_pdf_upload_redirects_to_imported_month_and_selection(self, import_receipt):
        import_receipt.return_value = (self.older, True)
        response = self.client.post(reverse("purchases:upload"), {
            "monat": "2026-12", "pdf": SimpleUploadedFile("beleg.pdf", b"%PDF-1.4"),
        })
        self.assertRedirects(
            response, reverse("purchases:overview") + f"?monat=2026-11&beleg={self.older.pk}#beleg",
        )

    def test_home_spending_charts_stay_visible_after_saving_preferences(self):
        self.receipt(self.owner, date(2026, 12, 4), "4.99", "3001", merchant=Receipt.Merchant.EDEKA)
        self.receipt(self.owner, date(2026, 12, 4), "3.99", "3002", merchant="")
        self.newer.total = Decimal("2.49")
        self.newer.save(update_fields=["total"])
        self.newer.lines.create(position=2, kind=ReceiptLine.Kind.DEPOSIT, description="Pfand", amount=Decimal("0.75"))
        self.newer.lines.create(position=3, kind=ReceiptLine.Kind.DEPOSIT, description="Leergut", amount=Decimal("-0.25"))
        self.client.get(reverse("purchases:overview"), {"haendler": "andere"})
        with patch("purchases.views.timezone.localdate", return_value=date(2026, 12, 5)):
            response = self.client.get(reverse("home"))
            self.assertEqual(response.context["cards"][0]["value"], "1,99 €")
            self.assertContains(response, "Ausgaben für Einkäufe")
            self.assertContains(response, "1,99 €")
            self.client.post(reverse("dashboard_settings"), {
                "modules": ["purchases"], "options": ["purchases.amount", "unknown.option"],
            })
            response = self.client.get(reverse("home"))
        self.assertEqual(response.context["cards"][0]["value"], "1,99 €")
        self.assertContains(response, "Ausgaben für Einkäufe bei Netto")
        overview_url = reverse("purchases:overview")
        self.assertRegex(
            response.content.decode(response.charset),
            rf'<h3\b[^>]*>\s*<a\b[^>]*\bhref="{overview_url}\?monat=2026-12&amp;haendler=netto"',
        )
        self.assertNotContains(response, "Details ›")
        self.assertContains(response, "Pfand bezahlt 0,75 € · zurückerhalten 0,25 €")
        self.assertNotContains(response, "4,99 €")
        self.assertNotContains(response, "3,99 €")
        self.assertEqual(
            self.client.get(reverse("purchases:overview")).context["merchant_filter"], "andere",
        )
        from core.models import DashboardPreferences
        self.assertEqual(DashboardPreferences.objects.get(owner=self.owner).visible_options, ["purchases.amount"])

    def test_home_spending_uses_calendar_periods_and_signed_receipt_totals(self):
        self.receipt(self.owner, date(2025, 10, 31), "50.00", "2001")
        self.receipt(self.owner, date(2025, 12, 28), "-2.50", "2002")
        self.receipt(self.owner, date(2025, 12, 29), "2.00", "2003")
        refund = self.receipt(self.owner, date(2026, 1, 4), "-2.00", "2004")
        refund.lines.create(position=1, kind=ReceiptLine.Kind.DEPOSIT, description="Leergut", amount=Decimal("-2.00"))
        self.receipt(self.owner, date(2026, 1, 5), "6.25", "2005")
        self.receipt(self.owner, date(2026, 1, 6), "50.00", "2006")
        self.receipt(self.owner, date(2026, 1, 5), "50.00", "2007", Receipt.Status.REVIEW)
        self.receipt(self.other_owner, date(2026, 1, 5), "50.00", "2008")
        with patch("purchases.views.timezone.localdate", return_value=date(2026, 1, 5)):
            response = self.client.get(reverse("home"))
        spending = next(
            section for section in response.context["sections"]
            if section["template"] == "purchases/dashboard_spending.html"
        )
        months, weeks = spending["data"]
        self.assertEqual(
            [(bar["label"], bar["value"]) for bar in months["bars"]],
            [("November 2025", "Keine Belege"), ("Dezember 2025", "-0,50 €"), ("Januar 2026", "6,25 €")],
        )
        self.assertEqual(
            [(bar["label"], bar["value"]) for bar in weeks["bars"]],
            [("KW 51/2025", "Keine Belege"), ("KW 52/2025", "-2,50 €"),
             ("KW 01/2026", "2,00 €"), ("KW 02/2026", "6,25 €")],
        )
        self.assertEqual(weeks["bars"][2]["deposit_refunded"], "2,00 €")
        self.assertContains(response, '<meter class="negative" value="2.50" max="6.25"></meter>', html=True)
        self.assertContains(response, '<time datetime="2026-01-04">04.01.2026</time>', html=True)

    @patch("core.modules.enabled_modules", return_value=())
    @patch("core.dashboard.active_modules", return_value=())
    def test_home_renders_when_no_modules_are_enabled(self, _dashboard, _navigation):
        response = self.client.get(reverse("home"))
        self.assertContains(response, "Du hast keine Module angeheftet.")
        self.assertNotContains(response, "Kassenbon importieren")
        self.assertNotContains(response, "Ausgaben für Einkäufe")

    def test_price_index_lists_only_owned_products_and_links_to_history(self):
        response = self.client.get(reverse("purchases:prices"))
        self.assertContains(response, "+11,1 %")
        self.assertContains(response, reverse("purchases:product", args=[self.product.pk]))
        self.assertNotContains(response, "Privater Artikel")

    def test_assisted_upload_requires_csrf_and_preserves_month(self):
        from django.test import Client
        guarded = Client(enforce_csrf_checks=True)
        guarded.cookies = self.client.cookies
        target = reverse("purchases:assisted_upload")
        self.assertEqual(guarded.post(target, {"monat": "2026-03"}).status_code, 403)
        response = self.client.post(target, {"monat": "2026-03", "datei":
            SimpleUploadedFile("test.json", b"{}")})
        self.assertRedirects(response, reverse("purchases:overview") + "?monat=2026-03")

