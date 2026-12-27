import json
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account
from core.tests.profiles import full_account
from core.agents import digest
from core.models import AgentToken, DashboardPreferences

from . import importer
from .models import (
    AdditionalPurchase, Asset, Depot, DepotShare, EntryDateStatus, ImportRun, Institution, Transaction, Valuation,
    validate_isin,
)
from .stats import Portfolio, chart

D = Decimal
TODAY = date(2026, 12, 14)


class Data(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.account = full_account(user=create(username="person"))
        cls.other_account = full_account(user=create(username="andere"))
        cls.user, cls.other = cls.account.user, cls.other_account.user

    def sign_in(self, account=None):
        account = account or self.account
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def asset(self, user=None, bank="Sparkasse", depot="Depot", name="Welt-ETF", **extra):
        user = user or self.user
        institution, _ = Institution.objects.get_or_create(owner=user, name=bank)
        account, _ = Depot.objects.get_or_create(owner=user, institution=institution, name=depot)
        return Asset.objects.create(owner=user, account=account, name=name, **extra)


class HoldingTests(Data):
    def test_estimate_count_only_includes_valued_open_positions(self):
        for name, estimated, value in [("A", True, 110), ("B", False, 120), ("C", True, None)]:
            asset = self.asset(name=name, entry_total=D("100"), entry_estimated=estimated)
            if value is not None:
                Valuation.objects.create(asset=asset, date=TODAY, value=value)
        holding = Portfolio(self.user, TODAY).totals().holding
        self.assertEqual((holding.count, holding.estimated_count, holding.change, holding.percent),
                         (2, 1, 30, 15))

    def test_estimate_form_and_visibility(self):
        a = self.asset()
        self.sign_in()
        url = reverse("investments:asset_edit", args=[a.pk])
        detail = reverse("investments:asset_detail", args=[a.pk])
        data = {"account": a.account_id, "name": a.name, "asset_class": a.asset_class}
        self.assertContains(self.client.post(url, {**data, "entry_estimated": "on"}),
                            "Bitte einen Einstand angeben")
        data["entry_price"] = "12.5"
        self.assertEqual(self.client.post(url, {**data, "entry_estimated": "on"}).status_code, 302)
        self.assertContains(self.client.get(detail), "Einstand geschätzt")
        Valuation.objects.create(asset=a, date=timezone.localdate(), value=20, quantity=2)
        overview = self.client.get(reverse("investments:overview"))
        self.assertContains(overview, "davon 1 geschätzt")
        self.assertContains(overview, "−5,00 €")
        self.assertContains(self.client.get(detail), "Einstand geschätzt")
        DepotShare.objects.create(depot=a.account, recipient=self.other)
        self.sign_in(self.other_account)
        shared = self.client.get(reverse("investments:shared_asset", args=[a.account_id, a.pk]))
        self.assertNotContains(shared, "Einstand geschätzt")
        self.assertEqual(self.client.post(url, data).status_code, 404)
        self.sign_in()
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertNotContains(self.client.get(detail), "Einstand geschätzt")
        self.assertNotContains(self.client.get(reverse("investments:overview")), "davon 1 geschätzt")

    def test_partial_costs_and_weighted_return(self):
        a = self.asset(entry_price=D("20"))
        b = self.asset(name="B", entry_total=D("150"))
        unknown = self.asset(name="C")
        for asset, value, quantity in [(a, 75, "2.5"), (b, 140, None), (unknown, 900, None)]:
            Valuation.objects.create(asset=asset, date=TODAY, value=value, quantity=quantity)
        Valuation.objects.create(asset=a, date=TODAY + timedelta(days=1), value=120, quantity=5)
        p = Portfolio(self.user, TODAY)
        result = p.totals().holding
        self.assertEqual((result.count, result.cost, result.change, result.percent), (2, 200, 15, D("7.5")))
        self.assertIsNone(p.totals().gain)
        self.assertIsNone(Portfolio(self.other, TODAY).totals().holding)

    def test_zero_missing_and_closed(self):
        a = self.asset(entry_price=D("0"))
        self.assertIsNone(Portfolio(self.user, TODAY).totals().holding)
        v = Valuation.objects.create(asset=a, date=TODAY, value=50)
        self.assertIsNone(Portfolio(self.user, TODAY).totals().holding)
        v.quantity = 1
        v.save()
        result = Portfolio(self.user, TODAY).totals().holding
        self.assertIsNone(result.percent)
        self.assertEqual(result.change, 50)
        a.closed_on = TODAY
        a.save()
        self.assertIsNone(Portfolio(self.user, TODAY).totals().holding)

    def test_owner_view_and_edit(self):
        self.sign_in()
        a = self.asset(entry_total=D("100"))
        Valuation.objects.create(asset=a, date=timezone.localdate(), value=90, quantity=4)
        for url in (reverse("investments:overview"), reverse("investments:asset_detail", args=[a.pk])):
            response = self.client.get(url)
            self.assertContains(response, "−10,00 €")
            self.assertContains(response, "−10,0 %")
        data = {"account": a.account_id, "name": a.name, "asset_class": a.asset_class,
                "entry_price": "10", "entry_total": "40"}
        url = reverse("investments:asset_edit", args=[a.pk])
        self.assertContains(self.client.post(url, data), "Bitte nur den Stückpreis")
        data.pop("entry_total")
        self.assertEqual(self.client.post(url, data).status_code, 302)
        a.refresh_from_db()
        self.assertEqual(a.entry_price, 10)
        self.assertIsNone(a.entry_total)


class PurchaseDateTests(Data):
    def test_owner_can_set_and_clear_entry_date_independently_of_cost(self):
        asset = self.asset()
        self.assertIsNone(asset.entry_date)
        self.assertEqual(asset.entry_date_status, EntryDateStatus.UNKNOWN)
        self.sign_in()
        edit = reverse("investments:asset_edit", args=[asset.pk])
        detail = reverse("investments:asset_detail", args=[asset.pk])
        overview = reverse("investments:overview")
        base = {"account": asset.account_id, "name": asset.name, "asset_class": asset.asset_class}
        day = "2018-03-15"

        for invalid in (
            {"entry_date": day, "entry_date_status": EntryDateStatus.UNKNOWN},
            {"entry_date": "", "entry_date_status": EntryDateStatus.ESTIMATED},
        ):
            self.assertContains(self.client.post(edit, {**base, **invalid}), "lass das Datum frei")
        self.assertContains(self.client.post(edit, {
            **base, "entry_date": (timezone.localdate() + timedelta(days=1)).isoformat(),
            "entry_date_status": EntryDateStatus.CONFIRMED,
        }), "Das Datum darf nicht in der Zukunft liegen.")

        self.assertRedirects(self.client.post(edit, {
            **base, "entry_date": day, "entry_date_status": EntryDateStatus.ESTIMATED,
        }), detail)
        asset.refresh_from_db()
        self.assertIsNone(asset.entry_price)
        self.assertIsNone(asset.entry_total)
        self.assertFalse(asset.entry_estimated)
        self.assertEqual(asset.entry_date, date.fromisoformat(day))
        self.assertEqual(asset.entry_date_status, EntryDateStatus.ESTIMATED)
        for url in (detail, overview):
            self.assertContains(self.client.get(url), 'Einstandsdatum <time datetime="2018-03-15">15.03.2018</time> (geschätzt)')

        # A form opened before the date fields were added can still save the cost.
        self.assertRedirects(self.client.post(edit, {**base, "entry_total": "50", "entry_estimated": "on"}), detail)
        asset.refresh_from_db()
        self.assertEqual(asset.entry_date, date.fromisoformat(day))
        self.assertEqual(asset.entry_date_status, EntryDateStatus.ESTIMATED)
        self.assertTrue(asset.entry_estimated)

        self.assertRedirects(self.client.post(edit, {
            **base, "entry_date": "", "entry_date_status": EntryDateStatus.UNKNOWN, "entry_total": "50",
        }), detail)
        asset.refresh_from_db()
        self.assertIsNone(asset.entry_date)
        self.assertEqual(asset.entry_date_status, EntryDateStatus.UNKNOWN)
        self.assertEqual(asset.entry_total, 50)
        self.assertContains(self.client.get(detail), "Einstandsdatum unbekannt")

    def test_additional_purchase_routes_only_allow_the_owner(self):
        asset = self.asset(entry_date=date(2018, 3, 15), entry_date_status=EntryDateStatus.CONFIRMED)
        DepotShare.objects.create(depot=asset.account, recipient=self.other)
        self.sign_in()
        detail = reverse("investments:asset_detail", args=[asset.pk])
        create = reverse("investments:additional_purchase_create", args=[asset.pk])

        self.assertContains(self.client.post(create, {"date": "", "date_status": EntryDateStatus.CONFIRMED}),
                            "lass das Datum frei")
        self.assertContains(self.client.post(create, {"date": "2018-03-14", "date_status": EntryDateStatus.CONFIRMED}),
                            "Das Kaufdatum darf nicht vor dem Einstandsdatum liegen.")
        self.assertRedirects(self.client.post(create, {"date": "2019-10-12", "date_status": EntryDateStatus.ESTIMATED}),
                             detail)
        purchase = asset.additional_purchases.get()
        edit = reverse("investments:additional_purchase_edit", args=[purchase.pk])
        delete = reverse("investments:additional_purchase_delete", args=[purchase.pk])
        self.assertContains(self.client.post(edit, {"date": "2018-03-14", "date_status": EntryDateStatus.ESTIMATED}),
                            "Das Kaufdatum darf nicht vor dem Einstandsdatum liegen.")
        self.assertRedirects(self.client.post(edit, {"date": "2020-06-08", "date_status": EntryDateStatus.CONFIRMED}),
                             detail)
        self.assertContains(self.client.post(reverse("investments:asset_edit", args=[asset.pk]), {
            "account": asset.account_id, "name": asset.name, "asset_class": asset.asset_class,
            "entry_date": "2020-06-09", "entry_date_status": EntryDateStatus.CONFIRMED,
        }), "Das Einstandsdatum darf nicht nach einem Nachkauf liegen.")
        self.assertContains(self.client.get(detail), '<time datetime="2020-06-08">08.06.2020</time> (belegt)')
        self.assertFalse(asset.transactions.exists())

        self.sign_in(self.other_account)
        for url in (create, edit, delete):
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.post(url).status_code, 404)
        for url in (
            reverse("investments:shared_depot", args=[asset.account_id]),
            reverse("investments:shared_asset", args=[asset.account_id, asset.pk]),
        ):
            response = self.client.get(url)
            self.assertNotContains(response, "15.03.2018")
            self.assertNotContains(response, "08.06.2020")
            self.assertNotContains(response, "Nachkauf eintragen")

        self.sign_in()
        self.assertContains(self.client.get(delete), "Der Nachkauf vom 08.06.2020 wird entfernt.")
        self.assertTrue(asset.additional_purchases.exists())
        self.assertRedirects(self.client.post(delete), detail)
        self.assertFalse(asset.additional_purchases.exists())
        self.assertContains(self.client.get(detail), '<time datetime="2018-03-15">15.03.2018</time> (belegt)')

    def test_database_rejects_an_inconsistent_date_status(self):
        asset = self.asset()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Asset.objects.filter(pk=asset.pk).update(entry_date_status=EntryDateStatus.CONFIRMED)
        with self.assertRaises(IntegrityError), transaction.atomic():
            AdditionalPurchase.objects.create(asset=asset, date=date(2018, 3, 15))


class PortfolioTests(Data):
    def test_values_carry_forward_and_closed_assets_count_zero(self):
        etf = self.asset(asset_class=Asset.AssetClass.ETF)
        plan = self.asset(bank="Bausparkasse", depot="Vertrag", name="Sparvertrag",
                          asset_class=Asset.AssetClass.SAVINGS)
        Valuation.objects.create(asset=etf, date=date(2025, 1, 31), value=D("1000"))
        Valuation.objects.create(asset=etf, date=date(2026, 6, 30), value=D("1500"))
        Valuation.objects.create(asset=plan, date=date(2025, 12, 31), value=D("500"))
        portfolio = Portfolio(self.user, TODAY)
        self.assertEqual(portfolio.totals().value, D("2000"))
        self.assertEqual(portfolio.value_at(etf, date(2025, 12, 31)), D("1000"))
        self.assertEqual(portfolio.value_at(etf, date(2025, 1, 30)), D("0"))
        self.assertEqual([g.label for g in portfolio.by_institution()], ["Sparkasse", "Bausparkasse"])
        self.assertEqual(portfolio.by_institution()[0].share, D(75))
        self.assertIn(plan, [position.asset for position in portfolio.stale_positions()])

        plan.closed_on = date(2026, 3, 1)
        plan.save()
        portfolio = Portfolio(self.user, TODAY)
        self.assertEqual(portfolio.totals().value, D("1500"))
        self.assertEqual(portfolio.value_at(plan, date(2026, 2, 28)), D("500"))
        self.assertNotIn(plan, [position.asset for position in portfolio.stale_positions()])

    def test_gain_only_for_assets_with_transactions(self):
        etf = self.asset()
        cash = self.asset(name="Tagesgeld")
        Valuation.objects.create(asset=etf, date=date(2026, 12, 1), value=D("1300"))
        Valuation.objects.create(asset=cash, date=date(2026, 12, 1), value=D("700"))
        Transaction.objects.create(asset=etf, date=date(2026, 1, 2), amount=D("1000"))
        Transaction.objects.create(asset=etf, date=date(2026, 5, 2), amount=D("100"),
                                   kind=Transaction.Kind.WITHDRAWAL)
        Transaction.objects.create(asset=etf, date=date(2026, 6, 2), amount=D("20"), kind=Transaction.Kind.INCOME)
        Transaction.objects.create(asset=etf, date=date(2026, 6, 3), amount=D("5"), kind=Transaction.Kind.FEE)
        totals = Portfolio(self.user, TODAY).totals()
        self.assertEqual(totals.value, D("2000"))
        self.assertEqual(totals.invested, D("905"))
        self.assertEqual(totals.gain, D("415"))

    def test_yearly_change_excludes_contributions(self):
        etf = self.asset()
        Transaction.objects.create(asset=etf, date=date(2025, 1, 1), amount=D("1000"))
        Valuation.objects.create(asset=etf, date=date(2025, 12, 31), value=D("1100"))
        Transaction.objects.create(asset=etf, date=date(2026, 7, 1), amount=D("500"))
        Valuation.objects.create(asset=etf, date=date(2026, 12, 1), value=D("1700"))
        rows = {row["year"]: row for row in Portfolio(self.user, TODAY).yearly()}
        self.assertEqual(rows[2025]["change"], D("100"))
        self.assertEqual(rows[2026]["net_flow"], D("500"))
        self.assertEqual(rows[2026]["change"], D("100"))
        self.assertAlmostEqual(float(rows[2026]["percent"]), 100 / 1350 * 100, places=3)

        timeline = Portfolio(self.user, TODAY).timeline()
        self.assertEqual(timeline[0]["date"], date(2025, 1, 31))
        self.assertEqual(timeline[-1]["date"], TODAY)
        drawn = chart(timeline)
        self.assertNotIn(",", drawn["y_ticks"][0]["y"])
        self.assertTrue(drawn["invested_line"])

    def test_first_valuation_without_bookings_is_opening_balance(self):
        old = self.asset(name="Altbestand")
        Valuation.objects.create(asset=old, date=date(2025, 6, 30), value=D("10000"))
        Valuation.objects.create(asset=old, date=date(2025, 12, 31), value=D("10500"))
        rows = {row["year"]: row for row in Portfolio(self.user, TODAY).yearly()}
        self.assertEqual(rows[2025]["change"], D("500"))
        self.assertEqual(rows[2025]["net_flow"], D("10000"))

    def test_value_before_first_valuation_is_invested_capital(self):
        etf = self.asset()
        Transaction.objects.create(asset=etf, date=date(2025, 3, 1), amount=D("1000"))
        Valuation.objects.create(asset=etf, date=date(2026, 3, 1), value=D("1200"))
        portfolio = Portfolio(self.user, TODAY)
        self.assertEqual(portfolio.value_at(etf, date(2025, 12, 31)), D("1000"))
        self.assertEqual({row["year"]: row["change"] for row in portfolio.yearly()}, {2025: D("0"), 2026: D("200")})

    def test_closed_depot_counts_zero(self):
        etf = self.asset()
        Valuation.objects.create(asset=etf, date=date(2025, 1, 1), value=D("100"))
        Depot.objects.filter(pk=etf.account_id).update(closed_on=date(2026, 1, 1))
        portfolio = Portfolio(self.user, TODAY)
        self.assertEqual(portfolio.totals().value, D("0"))
        self.assertTrue(portfolio.positions[0].closed)

    def test_isin_check_digit(self):
        validate_isin("IE00B4L5Y983")
        validate_isin("DE0005140008")
        with self.assertRaises(Exception):
            validate_isin("IE00B4L5Y984")


class IsolationTests(Data):
    def test_other_owners_data_is_invisible_and_not_editable(self):
        foreign = self.asset(user=self.other, bank="Fremdbank")
        value = Valuation.objects.create(asset=foreign, date=date(2026, 1, 1), value=D("99999"))
        entry = Transaction.objects.create(asset=foreign, date=date(2026, 1, 1), amount=D("1"))
        self.sign_in()
        response = self.client.get(reverse("investments:overview"))
        self.assertNotContains(response, "Fremdbank")
        self.assertNotContains(response, "99.999")
        for name, pk in [
            ("asset_detail", foreign.pk), ("asset_edit", foreign.pk), ("asset_delete", foreign.pk),
            ("valuation_create", foreign.pk), ("transaction_create", foreign.pk),
            ("valuation_edit", value.pk), ("valuation_delete", value.pk),
            ("transaction_edit", entry.pk), ("transaction_delete", entry.pk),
            ("account_edit", foreign.account_id), ("institution_edit", foreign.account.institution_id),
        ]:
            with self.subTest(view=name):
                self.assertEqual(self.client.get(reverse(f"investments:{name}", args=[pk])).status_code, 404)
                if name != "asset_detail":
                    self.assertEqual(self.client.post(reverse(f"investments:{name}", args=[pk])).status_code, 404)
        self.assertTrue(Asset.objects.filter(pk=foreign.pk).exists())

    def test_forms_reject_foreign_parents(self):
        foreign = self.asset(user=self.other, bank="Fremdbank")
        self.asset()
        self.sign_in()
        response = self.client.post(reverse("investments:asset_create"), {
            "account": foreign.account_id, "name": "Versuch", "asset_class": "etf",
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn("account", response.context["form"].errors)
        response = self.client.post(reverse("investments:account_create"), {
            "institution": foreign.account.institution_id, "name": "Versuch", "kind": "depot",
        })
        self.assertIn("institution", response.context["form"].errors)
        self.assertFalse(Asset.objects.filter(name="Versuch").exists())

    def test_login_required(self):
        response = self.client.get(reverse("investments:overview"))
        self.assertEqual(response.status_code, 302)


class AssetChartTests(Data):
    def test_owner_chart_cost_and_private_purchase_dates(self):
        asset = self.asset(entry_total=D("120.30"), entry_date=date(2022, 1, 1),
                           entry_date_status="estimated")
        Valuation.objects.create(asset=asset, date=date(2024, 1, 1), value=D("140"), quantity=D("3"))
        asset.additional_purchases.create(date=date(2023, 5, 6), date_status="confirmed")
        asset.additional_purchases.create(date=date(2023, 5, 6), date_status="estimated")
        asset.additional_purchases.create()
        for day in (date(2023, 5, 6), date(2023, 8, 1)):
            Transaction.objects.create(asset=asset, kind=Transaction.Kind.DEPOSIT, date=day, amount=D("12"))
        self.sign_in()
        response = self.client.get(reverse("investments:asset_detail", args=[asset.pk]))
        self.assertContains(response, 'id="asset-chart-entries"')
        entries = response.context["chart_entries"]
        self.assertEqual(entries["price"], D("40.10"))
        self.assertFalse(entries["estimated"])
        self.assertEqual([m["status"] for m in entries["markers"]],
                         ["estimated", "confirmed", "estimated", "booked"])
        DepotShare.objects.create(depot=asset.account, recipient=self.other)
        self.sign_in(self.other_account)
        shared = self.client.get(reverse("investments:shared_asset", args=[asset.account_id, asset.pk]))
        self.assertNotContains(shared, "asset-chart-entries")
        self.assertNotContains(shared, "2023-05-06")

    def test_owner_chart_includes_all_actual_stichtage_and_calculates_only_valid_unit_prices(self):
        asset = self.asset()
        first = date(2024, 1, 1)
        Valuation.objects.bulk_create([
            Valuation(asset=asset, date=first + timedelta(days=index), value=D("12.34"),
                      quantity=[D("2"), D("0"), D("-2"), None][index % 4])
            for index in reversed(range(503))
        ])
        self.sign_in()
        response = self.client.get(reverse("investments:asset_detail", args=[asset.pk]))
        self.assertContains(response, 'id="asset-chart-data"')
        self.assertEqual(len(response.context["valuations"]), 500)
        rows = response.context["chart_history"]
        self.assertEqual([row["date"] for row in rows], [
            (first + timedelta(days=index)).isoformat() for index in range(503)
        ])
        self.assertEqual([row["unit_price"] for row in rows[:4]], [D("6.17"), None, None, None])
        self.assertEqual(rows[0]["value"], D("12.34"))

    def test_shared_chart_has_only_the_authorized_assets_recorded_values(self):
        asset = self.asset()
        foreign = self.asset(depot="Weiteres Depot", name="Nicht geteilt")
        Valuation.objects.create(asset=asset, date=TODAY, value=D("50"), quantity=D("4"), source="Private Quelle")
        Valuation.objects.create(asset=foreign, date=TODAY, value=D("9999.99"), quantity=D("1"))
        DepotShare.objects.create(depot=asset.account, recipient=self.other)

        self.sign_in(self.other_account)
        response = self.client.get(reverse("investments:shared_asset", args=[asset.account_id, asset.pk]))
        self.assertContains(response, 'id="asset-chart-data"')
        self.assertEqual(response.context["chart_history"], [
            {"date": TODAY.isoformat(), "value": D("50"), "unit_price": D("12.5")},
        ])
        self.assertNotContains(response, "Private Quelle")
        self.assertNotContains(response, "9999.99")
        self.assertEqual(self.client.get(reverse(
            "investments:shared_asset", args=[asset.account_id, foreign.pk],
        )).status_code, 404)


class DepotShareTests(Data):
    def test_owner_can_grant_and_revoke_read_access(self):
        asset = self.asset(name="Geteilte Anlage")
        depot = asset.account
        management = reverse("investments:account_shares", args=[depot.pk])
        shared = reverse("investments:shared_depot", args=[depot.pk])
        detail = reverse("investments:shared_asset", args=[depot.pk, asset.pk])
        self.assertEqual(self.client.get(shared).status_code, 302)
        self.sign_in(self.other_account)
        self.assertEqual(self.client.get(shared).status_code, 404)
        self.assertEqual(self.client.get(detail).status_code, 404)

        self.sign_in()
        for username in [self.user.username, "unbekannt"]:
            with self.subTest(username=username):
                response = self.client.post(management, {"username": username})
                self.assertIn("username", response.context["form"].errors)
        self.assertFalse(DepotShare.objects.exists())
        for _ in range(2):
            self.assertRedirects(self.client.post(management, {"username": self.other.username}), management)
        share = depot.shares.get()
        self.assertEqual(share.recipient, self.other)
        revoke = reverse("investments:account_share_revoke", args=[depot.pk, share.pk])
        self.assertEqual(self.client.get(revoke).status_code, 405)

        self.sign_in(self.other_account)
        response = self.client.get(reverse("investments:overview"))
        self.assertContains(response, shared)
        self.assertEqual(response.context["totals"].value, D("0"))
        self.assertContains(self.client.get(shared), "Geteilte Anlage")
        self.assertContains(self.client.get(shared), "<strong>—</strong>", html=True)
        self.assertContains(self.client.get(detail), "Geteilte Anlage")
        self.assertEqual(self.client.post(shared).status_code, 405)
        self.assertEqual(self.client.get(management).status_code, 404)
        self.assertEqual(self.client.post(management, {"username": self.user.username}).status_code, 404)
        self.assertEqual(self.client.post(revoke).status_code, 404)

        self.sign_in()
        self.assertRedirects(self.client.post(revoke), management)
        self.sign_in(self.other_account)
        self.assertEqual(self.client.get(shared).status_code, 404)
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertNotContains(self.client.get(reverse("investments:overview")), shared)

    def test_shared_views_limit_data_and_keep_owner_routes_private(self):
        asset = self.asset(name="Geteilte Anlage", notes="Private Anlage")
        depot = asset.account
        depot.holder_name = "Gemeinschaft A und B"
        depot.notes = "Privates Depot"
        depot.save()
        depot.institution.notes = "Private Bank"
        depot.institution.save()
        hidden = self.asset(depot="Zweites Depot", name="Private Schwesteranlage")
        valuation = Valuation.objects.create(
            asset=asset, date=timezone.localdate(), value=D("875.50"), source="Private Wertquelle",
        )
        entry = Transaction.objects.create(
            asset=asset, date=timezone.localdate(), amount=D("120.25"),
            note="Private Buchungsnotiz", reference="Private Referenz", source="Private Buchungsquelle",
        )
        DepotShare.objects.create(depot=depot, recipient=self.other)

        self.sign_in(self.other_account)
        shared = reverse("investments:shared_depot", args=[depot.pk])
        response = self.client.get(shared)
        self.assertContains(response, "Gemeinschaft A und B")
        self.assertContains(response, "875,50 €")
        self.assertNotContains(response, hidden.name)
        self.assertNotContains(response, depot.notes)
        self.assertNotContains(response, depot.institution.notes)
        self.assertIn("no-store", response.headers["Cache-Control"])

        response = self.client.get(reverse("investments:shared_asset", args=[depot.pk, asset.pk]))
        self.assertContains(response, "120,25 €")
        self.assertContains(response, "875,50 €")
        for private in [asset.notes, entry.note, entry.reference, entry.source, valuation.source]:
            self.assertNotContains(response, private)
        self.assertNotContains(response, reverse("investments:asset_edit", args=[asset.pk]))

        for name, args in [
            ("shared_depot", [hidden.account_id]),
            ("shared_asset", [depot.pk, hidden.pk]),
            ("asset_detail", [asset.pk]),
        ]:
            with self.subTest(view=name):
                self.assertEqual(self.client.get(reverse(f"investments:{name}", args=args)).status_code, 404)
        for name, pk in [
            ("account_edit", depot.pk), ("account_delete", depot.pk),
            ("asset_edit", asset.pk), ("asset_delete", asset.pk),
            ("valuation_create", asset.pk), ("transaction_create", asset.pk),
            ("valuation_edit", valuation.pk), ("valuation_delete", valuation.pk),
            ("transaction_edit", entry.pk), ("transaction_delete", entry.pk),
        ]:
            with self.subTest(view=name):
                self.assertEqual(self.client.post(reverse(f"investments:{name}", args=[pk])).status_code, 404)

    def test_holder_name_is_optional_and_editable_for_empty_depot(self):
        self.sign_in()
        institution = Institution.objects.create(owner=self.user, name="Testbank")
        self.client.post(reverse("investments:account_create"), {
            "institution": institution.pk, "name": "Leeres Depot", "kind": "depot",
        })
        depot = Depot.objects.get(owner=self.user)
        self.assertEqual(depot.holder_name, "")
        response = self.client.post(reverse("investments:account_edit", args=[depot.pk]), {
            "institution": institution.pk, "name": depot.name, "kind": "depot", "holder_name": "A und B",
        })
        self.assertRedirects(response, reverse("investments:overview"))
        depot.refresh_from_db()
        self.assertEqual(depot.holder_name, "A und B")
        response = self.client.get(reverse("investments:overview"))
        self.assertContains(response, "A und B")
        self.assertContains(response, reverse("investments:account_shares", args=[depot.pk]))


class EntryFlowTests(Data):
    def test_manual_setup_and_monthly_savings_plan(self):
        self.sign_in()
        self.client.post(reverse("investments:institution_create"), {"name": "ING"})
        institution = Institution.objects.get(owner=self.user)
        response = self.client.post(reverse("investments:account_create"), {
            "institution": institution.pk, "name": "Sparplan-Depot", "kind": "depot",
        })
        depot = Depot.objects.get(owner=self.user)
        self.assertRedirects(response, reverse("investments:asset_create") + f"?depot={depot.pk}")
        self.client.post(reverse("investments:asset_create"), {
            "account": depot.pk, "name": "MSCI World", "asset_class": "etf", "isin": "ie00b4l5y983",
            "monthly_rate": "100",
        })
        asset = Asset.objects.get(owner=self.user)
        self.assertEqual(asset.isin, "IE00B4L5Y983")
        response = self.client.post(reverse("investments:transaction_create", args=[asset.pk]), {
            "date": "2026-01-31", "kind": "deposit", "amount": "100", "repeat_until": "2026-06-30",
        })
        self.assertRedirects(response, reverse("investments:asset_detail", args=[asset.pk]))
        self.assertEqual(
            list(asset.transactions.order_by("date").values_list("date", flat=True)),
            [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30), date(2026, 5, 31),
             date(2026, 6, 30)],
        )
        response = self.client.post(reverse("investments:valuation_create", args=[asset.pk]), {
            "date": "2026-06-30", "value": "640.50",
        })
        self.assertEqual(asset.valuations.get().value, D("640.50"))
        response = self.client.post(reverse("investments:valuation_create", args=[asset.pk]), {
            "date": "2026-06-30", "value": "1",
        })
        self.assertIn("date", response.context["form"].errors)
        response = self.client.get(reverse("investments:overview"))
        self.assertContains(response, "640,50 €")
        self.assertContains(response, "+40,50 €")
        self.assertContains(response, 'class="chart-value"')

    def test_bulk_valuation(self):
        first, second = self.asset(), self.asset(name="Fonds")
        self.sign_in()
        response = self.client.post(reverse("investments:bulk_valuation"), {
            "date": "2026-12-01", f"asset_{first.pk}": "10.5", f"asset_{second.pk}": "",
        })
        self.assertRedirects(response, reverse("investments:overview"))
        self.assertEqual(Valuation.objects.get(asset=first).value, D("10.50"))
        self.assertFalse(Valuation.objects.filter(asset=second).exists())
        self.client.post(reverse("investments:bulk_valuation"), {"date": "2026-12-01", f"asset_{first.pk}": "11"})
        self.assertEqual(Valuation.objects.get(asset=first).value, D("11"))

    def test_bulk_valuation_keeps_quantity_and_gain(self):
        asset, savings = self.asset(), self.asset(name="Sparvertrag")
        asset.entry_price = D("80")
        asset.save()
        Valuation.objects.create(asset=asset, date=date(2026, 10, 1), value=D("9000"), quantity=D("100.5"))
        # An earlier bulk entry without a quantity must not hide the last known one.
        Valuation.objects.create(asset=asset, date=date(2026, 11, 1), value=D("9100"))
        self.sign_in()
        url = reverse("investments:bulk_valuation")
        form = self.client.get(url).context["form"]
        self.assertEqual(form[f"quantity_{asset.pk}"].value(), "100.5")
        self.assertNotIn(f"quantity_{savings.pk}", form.fields)
        self.client.post(url, {
            "date": "2026-12-01", f"asset_{asset.pk}": "10000", f"quantity_{asset.pk}": "100.5",
        })
        self.assertEqual(Valuation.objects.get(asset=asset, date=date(2026, 12, 1)).quantity, D("100.5"))
        self.assertEqual(Portfolio(self.user, TODAY).totals().holding.change, D("1960"))

    def test_institution_with_depots_cannot_be_deleted(self):
        asset = self.asset()
        self.sign_in()
        self.client.post(reverse("investments:institution_delete", args=[asset.account.institution_id]))
        self.assertTrue(Institution.objects.filter(pk=asset.account.institution_id).exists())

    def test_overview_renders_chart_and_tables(self):
        asset = self.asset()
        Valuation.objects.create(asset=asset, date=date(2024, 3, 1), value=D("1000"))
        Valuation.objects.create(asset=asset, date=date(2026, 3, 1), value=D("1234567.89"))
        self.sign_in()
        response = self.client.get(reverse("investments:overview") + "?gruppe=klasse")
        self.assertContains(response, 'class="chart-value"')
        self.assertContains(response, "1.234.567,89 €")
        self.assertContains(response, "Jahresendwerte nach Anlageklasse")
        self.assertNotContains(response, "style=")


class ImportTests(Data):
    CSV = (
        "typ;bank;depot;anlage;isin;anlageklasse;datum;wert;stueck;art;betrag;referenz\n"
        "wert;comdirect;Depot;MSCI World;IE00B4L5Y983;etf;31.12.2025;12.345,67;123,5;;;\n"
        "buchung;comdirect;Depot;MSCI World;IE00B4L5Y983;etf;01.12.2025;;;einzahlung;250,00;A1\n"
    ).encode()

    def upload(self, content, **options):
        self.sign_in()
        return self.client.post(reverse("investments:import"), {
            "upload": SimpleUploadedFile("auszug.csv", content), **options,
        })

    def test_dry_run_saves_nothing(self):
        response = self.upload(self.CSV, dry_run="on")
        report = response.context["report"]
        self.assertTrue(report.ok)
        self.assertEqual(report.created_values, 1)
        self.assertFalse(Asset.objects.exists())
        self.assertFalse(ImportRun.objects.exists())

    def test_import_creates_structure_and_is_idempotent(self):
        self.upload(self.CSV)
        asset = Asset.objects.get(owner=self.user)
        self.assertEqual(asset.asset_class, Asset.AssetClass.ETF)
        self.assertEqual(asset.valuations.get().value, D("12345.67"))
        self.assertEqual(asset.valuations.get().quantity, D("123.5"))
        report = self.upload(self.CSV).context["report"]
        self.assertEqual((report.unchanged_values, report.duplicate_transactions), (1, 1))
        self.assertEqual(Transaction.objects.count(), 1)

    def test_conflicts_and_overwrite(self):
        self.upload(self.CSV)
        changed = self.CSV.replace(b"12.345,67", b"13.000,00")
        report = self.upload(changed).context["report"]
        self.assertEqual(len(report.conflicts), 1)
        self.assertEqual(Valuation.objects.get().value, D("12345.67"))
        report = self.upload(changed, overwrite="on").context["report"]
        self.assertEqual(report.updated_values, 1)
        self.assertEqual(Valuation.objects.get().value, D("13000"))

    def test_any_error_rolls_back_everything(self):
        broken = self.CSV + b"wert;comdirect;Depot;MSCI World;;;31.12.2025;abc;;;;\n"
        report = self.upload(broken).context["report"]
        self.assertFalse(report.ok)
        self.assertEqual(report.errors[0]["eintrag"], 3)
        self.assertFalse(Asset.objects.exists())
        self.assertFalse(Valuation.objects.exists())

    def test_undo_removes_created_entries(self):
        self.upload(self.CSV)
        run = ImportRun.objects.get()
        response = self.client.post(reverse("investments:import_undo", args=[run.pk]))
        self.assertRedirects(response, reverse("investments:import"))
        self.assertFalse(Valuation.objects.exists())
        self.assertFalse(Transaction.objects.exists())

    def test_foreign_import_run_cannot_be_undone(self):
        run = ImportRun.objects.create(owner=self.other, channel="web")
        self.sign_in()
        self.assertEqual(self.client.post(reverse("investments:import_undo", args=[run.pk])).status_code, 404)

    def test_import_matches_only_own_assets(self):
        self.asset(user=self.other, bank="comdirect", name="MSCI World", isin="IE00B4L5Y983")
        report = importer.run_import(self.user, [
            {"typ": "wert", "isin": "IE00B4L5Y983", "datum": "2026-01-01", "wert": "1"},
        ], channel="web", may_create=False)
        self.assertFalse(report.ok)
        self.assertFalse(Valuation.objects.exists())

    def test_identical_bookings_in_one_file_are_kept(self):
        self.asset(bank="comdirect", name="MSCI World")
        row = {"typ": "buchung", "bank": "comdirect", "depot": "Depot", "anlage": "MSCI World",
               "datum": "2026-01-02", "art": "kauf", "betrag": "50"}
        report = importer.run_import(self.user, [row, row], channel="web")
        self.assertEqual(report.created_transactions, 2)
        report = importer.run_import(self.user, [row, row], channel="web")
        self.assertEqual((report.created_transactions, report.duplicate_transactions), (0, 2))

    def test_reference_with_other_data_is_a_conflict(self):
        self.upload(self.CSV)
        report = self.upload(self.CSV.replace(b"250,00;A1", b"260,00;A1")).context["report"]
        self.assertEqual(len(report.conflicts), 1)
        self.assertEqual(Transaction.objects.get().amount, D("250"))

    def test_value_parsing(self):
        self.assertEqual(importer.parse_decimal("1.234,5", "wert", 2), D("1234.5"))
        self.assertEqual(importer.parse_decimal(12.25, "wert", 2), D("12.25"))
        self.assertEqual(importer.parse_decimal("1234.56 €", "wert", 2), D("1234.56"))
        for bad in ("-1", "1,234", "abc", True, None):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                importer.parse_decimal(bad, "wert", 2)


class AgentApiTests(Data):
    PAYLOAD = {
        "format": "rainer-geldanlagen/1", "quelle": "PDF Depotauszug 11/2026",
        "eintraege": [{"typ": "wert", "bank": "DKB", "depot": "Depot", "anlage": "Fonds", "datum": "2026-11-30",
                       "wert": "2500.00", "anlageklasse": "gemanagter fonds"}],
    }

    def token(self, scopes, account=None, days=30, name="Browser-Agent"):
        account = account or self.account
        raw = "rat_" + "a" * 43 if account == self.account else "rat_" + "b" * 43
        AgentToken.objects.create(account=account, account_epoch=account.epoch, name=name, token_digest=digest(raw),
                                  scopes=scopes, expires_at=timezone.now() + timedelta(days=days))
        return raw

    def post(self, raw, payload=None):
        return self.client.post(reverse("investments:agent_import"), json.dumps(payload or self.PAYLOAD),
                                content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {raw}")

    def test_requires_valid_token_and_scope(self):
        self.assertEqual(self.post("rat_" + "x" * 43).status_code, 401)
        self.assertEqual(self.client.get(reverse("investments:agent_positions")).status_code, 401)
        raw = self.token(["investments.read"])
        self.assertEqual(self.post(raw).status_code, 403)
        self.assertFalse(Valuation.objects.exists())

    def test_import_with_create_scope(self):
        raw = self.token(["investments.import", "investments.create"])
        response = self.post(raw)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["werte_neu"], 1)
        asset = Asset.objects.get(owner=self.user)
        self.assertEqual(asset.asset_class, Asset.AssetClass.MANAGED)
        run = ImportRun.objects.get()
        self.assertEqual((run.channel, run.source, run.token.name), ("agent", "PDF Depotauszug 11/2026",
                                                                    "Browser-Agent"))
        self.assertIsNotNone(AgentToken.objects.get().last_used_at)

    def test_import_without_create_scope_needs_existing_asset(self):
        raw = self.token(["investments.import"])
        response = self.post(raw)
        self.assertEqual(response.status_code, 422)
        self.assertFalse(Asset.objects.exists())
        self.asset(bank="DKB", name="Fonds")
        self.assertEqual(self.post(raw).status_code, 200)

    def test_dry_run_via_api(self):
        raw = self.token(["investments.import", "investments.create"])
        response = self.post(raw, {**self.PAYLOAD, "nur_pruefen": True})
        self.assertEqual(response.json()["gespeichert"], False)
        self.assertFalse(Asset.objects.exists())

    def test_positions_only_for_token_owner(self):
        self.asset(name="Meins", isin="DE0005140008")
        foreign = self.asset(user=self.other, name="Fremd")
        DepotShare.objects.create(depot=foreign.account, recipient=self.user)
        raw = self.token(["investments.read"])
        response = self.client.get(reverse("investments:agent_positions"), HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.assertEqual([row["anlage"] for row in response.json()["anlagen"]], ["Meins"])

    def test_token_invalid_after_epoch_change_or_expiry(self):
        raw = self.token(["investments.read"])
        Account.objects.filter(pk=self.account.pk).update(epoch=self.account.epoch + 1)
        response = self.client.get(reverse("investments:agent_positions"), HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.assertEqual(response.status_code, 401)
        AgentToken.objects.all().delete()
        Account.objects.filter(pk=self.account.pk).update(epoch=self.account.epoch)
        raw = self.token(["investments.read"], days=-1)
        response = self.client.get(reverse("investments:agent_positions"), HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.assertEqual(response.status_code, 401)

    def test_session_alone_does_not_authorize_api(self):
        self.sign_in()
        self.assertEqual(self.client.get(reverse("investments:agent_positions")).status_code, 401)

    def test_rejects_bad_payloads(self):
        raw = self.token(["investments.import"])
        response = self.client.post(reverse("investments:agent_import"), "x", content_type="text/plain",
                                    HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.assertEqual(response.status_code, 415)
        self.assertEqual(self.post(raw, {"format": "anders", "eintraege": []}).status_code, 400)


class AgentTokenManagementTests(Data):
    def test_create_shows_token_once_and_revoke(self):
        self.sign_in()
        response = self.client.post(reverse("agent_tokens"), {
            "name": "Browser-Agent", "scopes": ["investments.read", "investments.import"], "valid_days": "90",
        })
        raw = response.context["new_token"]
        self.assertTrue(raw.startswith("rat_"))
        token = AgentToken.objects.get()
        self.assertEqual(token.token_digest, digest(raw))
        self.assertNotIn(raw, json.dumps(list(AgentToken.objects.values_list("token_digest", "name"))))
        self.assertNotContains(self.client.get(reverse("agent_tokens")), raw)
        api = self.client.get(reverse("investments:agent_positions"), HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.assertEqual(api.status_code, 200)

        self.sign_in(self.other_account)
        self.assertEqual(self.client.post(reverse("agent_token_revoke", args=[token.pk])).status_code, 404)
        self.sign_in()
        self.client.post(reverse("agent_token_revoke", args=[token.pk]))
        self.assertFalse(AgentToken.objects.exists())

    def test_unknown_scope_rejected(self):
        self.sign_in()
        response = self.client.post(reverse("agent_tokens"), {
            "name": "x", "scopes": ["purchases.everything"], "valid_days": "30",
        })
        self.assertIn("scopes", response.context["form"].errors)
        self.assertFalse(AgentToken.objects.exists())


class OfflineTests(Data):
    def test_finance_pages_are_not_cached_offline(self):
        from core.modules import offline_prefixes
        self.assertNotIn("/geldanlagen/", offline_prefixes())


class DashboardTests(Data):
    def test_total_card_is_opt_in(self):
        asset = self.asset()
        Valuation.objects.create(asset=asset, date=date(2026, 1, 1), value=D("4321"))
        self.sign_in()
        self.assertNotContains(self.client.get(reverse("home")), "4.321,00 €")
        DashboardPreferences.objects.create(owner=self.user, pinned_modules=[],
                                            visible_options=["investments.total"])
        self.assertContains(self.client.get(reverse("home")), "4.321,00 €")


@mock.patch("investments.stats.STALE_AFTER", timedelta(days=1))
class StaleWarningTests(Data):
    def test_overview_names_stale_values(self):
        asset = self.asset(name="Alter Fonds")
        Valuation.objects.create(asset=asset, date=timezone.localdate() - timedelta(days=5), value=D("1"))
        self.sign_in()
        self.assertContains(self.client.get(reverse("investments:overview")), "Seit über drei Monaten")
