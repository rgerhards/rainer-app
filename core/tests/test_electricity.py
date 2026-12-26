from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.db import OperationalError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account
from core.electricity import (
    API_TIMEOUT_SECONDS,
    _fetch_dataset,
    _latest_rows,
    electricity_dashboard,
    electricity_price_history,
    parse_market_document,
    refresh_electricity,
)
from core.energy_views import _gas_home_chart, _price_home_chart
from core.gas_storage import SNAPSHOT as GAS_SNAPSHOT
from core.models import EnergySnapshot


def _document(*series):
    return ('<MarketDocument xmlns="urn:entsoe:example">' + "".join(series) + "</MarketDocument>").encode()


def _series(metadata, points, curve="A01"):
    return f"""
        <TimeSeries>
          {metadata}<curveType>{curve}</curveType>
          <Period>
            <timeInterval><start>2026-10-25T00:00Z</start><end>2026-10-25T01:00Z</end></timeInterval>
            <resolution>PT15M</resolution>
            {points}
          </Period>
        </TimeSeries>
    """


class ElectricityTests(SimpleTestCase):
    def test_day_ahead_price_spans_a03_blocks_and_keeps_negative_prices(self):
        xml = _document(_series(
            "<currency_Unit.name>EUR</currency_Unit.name><price_Measure_Unit.name>MWH</price_Measure_Unit.name>",
            "<Point><position>1</position><price.amount>-9.50</price.amount></Point>"
            "<Point><position>3</position><price.amount>12.00</price.amount></Point>",
            curve="A03",
        ))
        observations = parse_market_document(xml, "price")
        previous = _latest_rows(observations, "price", datetime.fromisoformat("2026-10-25T00:29Z"))[""]
        current = _latest_rows(observations, "price", datetime.fromisoformat("2026-10-25T00:30Z"))[""]
        self.assertEqual(previous["value"], Decimal("-9.50"))
        self.assertEqual(current["value"], Decimal("12.00"))
        self.assertEqual(_latest_rows(observations, "price", datetime.fromisoformat("2026-10-25T01:00Z")), {})

    def test_generation_excludes_storage_consumption_and_unfinished_periods(self):
        metadata = (
            "<quantity_Measure_Unit.name>MAW</quantity_Measure_Unit.name>"
            "<MktPSRType><psrType>B10</psrType></MktPSRType>"
        )
        xml = _document(
            _series(metadata,
                    "<Point><position>1</position><quantity>100</quantity></Point>"
                    "<Point><position>2</position><quantity>200</quantity></Point>"),
            _series(metadata + "<outBiddingZone_Domain.mRID>DE</outBiddingZone_Domain.mRID>",
                    "<Point><position>1</position><quantity>900</quantity></Point>"),
        )
        observations = parse_market_document(xml, "generation")
        self.assertEqual(len(observations), 2)
        current = _latest_rows(observations, "generation", datetime.fromisoformat("2026-10-25T00:25Z"))
        self.assertEqual(current["B10"]["value"], Decimal("100"))

    @override_settings(ENTSOE_API_TOKEN="")
    def test_unconfigured_dashboard_does_not_query_entsoe(self):
        with patch("core.electricity._fetch_dataset") as fetch:
            data = electricity_dashboard()
        self.assertFalse(data["configured"])
        fetch.assert_not_called()

    def test_fetch_allows_slow_transparency_response(self):
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b'<Acknowledgement_MarketDocument xmlns="urn:entsoe:example"/>'
        opener = MagicMock()
        opener.open.return_value = response
        with patch("core.electricity.build_opener", return_value=opener):
            self.assertEqual(_fetch_dataset("load", datetime.fromisoformat("2026-10-25T00:25:00+00:00"), "token"), [])
        opener.open.assert_called_once()
        self.assertEqual(opener.open.call_args.kwargs["timeout"], API_TIMEOUT_SECONDS)


@override_settings(ENTSOE_API_TOKEN="test-token")
class ElectricitySnapshotTests(TestCase):
    def test_price_page_reads_one_snapshot_even_if_only_load_is_available(self):
        now = timezone.now()
        EnergySnapshot.objects.create(source="entsoe:load", data=[
            ("", now - timedelta(minutes=15), now, Decimal("45678")),
        ])
        with self.assertNumQueries(1):
            context = electricity_price_history()
        self.assertTrue(context["pending"])
        self.assertFalse(context["data"]["pending"])
        self.assertEqual(context["data"]["load"]["value"], Decimal("45678"))

    def test_invalid_stored_intervals_are_ignored(self):
        EnergySnapshot.objects.create(
            source="entsoe:price",
            data=[
                [""], "malformed",
                ["", "invalid-date", "2026-10-25T01:00Z", "8"],
                ["", "2026-10-25T00:00Z", "2026-10-25T01:00Z", "NaN"],
            ],
        )
        self.assertIsNone(electricity_dashboard()["price"])
        self.assertEqual(electricity_price_history()["price_history"], [])

    def test_energy_routes_require_login_and_page_requests_do_not_fetch(self):
        overview_url = reverse("energy:overview")
        price_url = reverse("energy:price_history")
        self.assertEqual(price_url, "/energie/strompreis/")
        for url in (overview_url, price_url):
            self.assertEqual(self.client.get(url, secure=True).status_code, 302)
        user = get_user_model().objects.create_user("energy-test")
        account = Account.objects.create(user=user)
        self.client.force_login(user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()
        now = timezone.now()
        EnergySnapshot.objects.create(source="entsoe:price", data=[
            ("", now - timedelta(minutes=5), now + timedelta(minutes=10), Decimal("42.50")),
            ("", now + timedelta(minutes=15), now + timedelta(minutes=30), Decimal("-2.25")),
        ])
        gas_day = timezone.localdate(now) - timedelta(days=1)
        EnergySnapshot.objects.create(source=GAS_SNAPSHOT, data={
            "latest": {"date": gas_day, "value": 60.25},
            "series": [{"date": gas_day, "value": 60.25}],
        })
        with patch("core.electricity._fetch_dataset") as electricity, patch("core.gas_storage.urlopen") as gas:
            overview = self.client.get(overview_url, secure=True)
            self.assertTemplateUsed(overview, "energy/overview.html")
            self.assertContains(overview, f'href="{overview_url}" aria-current="true"')
            self.assertContains(overview, f'href="{price_url}"')
            self.assertContains(overview, 'id="gas-storage-title"')
            self.assertContains(overview, 'id="electricity-price-chart" data-window-start=')
            self.assertTemplateUsed(self.client.get(price_url, secure=True), "electricity/price_history.html")
            home = self.client.get(reverse("home"), secure=True)
            self.assertTemplateUsed(home, "dashboard.html")
            self.assertTemplateUsed(home, "energy/home.html")
            self.assertIn("energy", home.context["pinned_keys"])
            html = home.content.decode(home.charset)
            self.assertRegex(
                html,
                r'(?s)<h3\b[^>]*\bid="home-gas-title"[^>]*>\s*(?:<svg\b.*?</svg>\s*)?'
                rf'<a\b[^>]*\bhref="{overview_url}#gas-storage-title"',
            )
            self.assertRegex(
                html,
                r'(?s)<h3\b[^>]*\bid="home-power-title"[^>]*>\s*(?:<svg\b.*?</svg>\s*)?'
                rf'<a\b[^>]*\bhref="{price_url}"',
            )
            self.assertNotContains(home, "Zum Gasspeicherverlauf")
            self.assertNotContains(home, "Zum Börsenpreisverlauf")
            self.assertContains(home, 'aria-labelledby="home-gas-chart-label"')
            self.assertContains(home, 'aria-labelledby="home-power-chart-label"')
            self.assertContains(home, "60,25")
            self.assertContains(home, "-2,25 – 42,50")
            self.assertContains(home, "Jetzt 42,50")
            self.assertNotContains(home, "7 Tage bis zum Messstand")
            self.assertContains(home, "Preise nur für einen Teil des Zeitraums verfügbar.")
        electricity.assert_not_called()
        gas.assert_not_called()

    def test_gas_home_chart_shows_small_changes_and_breaks_at_missing_days(self):
        day = timezone.localdate()
        chart = _gas_home_chart({
            "latest": {"date": day, "value": 45.05},
            "series": [{"date": (day - timedelta(days=offset)).isoformat(), "value": value}
                       for offset, value in [(7, 85), (6, 45.55), (5, 45.35)]],
        })
        self.assertEqual(chart["path"], "M3.00 4.00 L35.33 20.00 M197.00 44.00")
        self.assertEqual(len(chart["markers"]), 3)

    def test_price_outlook_clips_intervals_and_keeps_unpublished_time_visible(self):
        now = datetime.fromisoformat("2026-10-25T00:05Z")
        day_end = now + timedelta(hours=24)
        first_end = now + timedelta(minutes=10)
        last_start = now + timedelta(hours=23)
        EnergySnapshot.objects.create(source="entsoe:price", data=[
            ("", now - timedelta(minutes=5), first_end, Decimal("-2.25")),
            ("", last_start, day_end + timedelta(hours=1), Decimal("55.50")),
        ])
        with patch("django.utils.timezone.now", return_value=now):
            outlook = electricity_dashboard(include_outlook=True)["outlook"]
        self.assertEqual(outlook["start"], now.isoformat())
        self.assertEqual(outlook["end"], day_end.isoformat())
        self.assertEqual(outlook["points"], [
            {"start": now.isoformat(), "end": first_end.isoformat(), "value": -2.25},
            {"start": last_start.isoformat(), "end": day_end.isoformat(), "value": 55.50},
        ])
        self.assertTrue(outlook["has_gaps"])
        chart = _price_home_chart(outlook)
        self.assertEqual(chart["path"], "M0.00 44.00 H1.39 M191.67 4.00 H200.00")
        self.assertIsNotNone(chart["zero"])
        self.assertEqual(chart["ticks"], [("40.97", 6), ("140.97", 18), ("190.97", 0)])

    def test_dashboard_does_not_fetch_on_missing_snapshot_or_database_error(self):
        with patch("core.electricity._fetch_dataset") as fetch:
            self.assertTrue(electricity_dashboard()["pending"])
            with patch("core.energy.EnergySnapshot.objects.filter", side_effect=OperationalError):
                self.assertTrue(electricity_dashboard()["pending"])
        fetch.assert_not_called()

    def test_uses_stored_intervals_and_preserves_values_when_refresh_fails(self):
        now = datetime.fromisoformat("2026-10-25T00:40Z")
        previous = now - timedelta(minutes=25)
        current = now - timedelta(minutes=10)
        future = now + timedelta(minutes=5)
        unused = now - timedelta(days=2)
        observations = [
            ("", unused, unused + timedelta(minutes=15), Decimal("0.00")),
            ("", previous, current, Decimal("20.55")),
            ("", current, future, Decimal("-2.25")),
            ("", future, future + timedelta(hours=1), Decimal("55.50")),
        ]
        with patch("django.utils.timezone.now", return_value=now), patch(
            "core.electricity._fetch_dataset",
            side_effect=lambda dataset, *_: observations if dataset == "price" else [],
        ):
            self.assertEqual(refresh_electricity(now), 1)

        with patch("django.utils.timezone.now", return_value=now), patch(
            "core.electricity._fetch_dataset", side_effect=TimeoutError,
        ) as fetch:
            self.assertEqual(refresh_electricity(now), 0)
            fetch.reset_mock()
            detail = electricity_price_history()
            overview = electricity_dashboard()
            fetch.assert_not_called()
        self.assertEqual(overview["price"]["value"], Decimal("-2.25"))
        self.assertEqual([row["start"] for row in detail["price_history"]], [previous, current, future])
        self.assertEqual([row["future"] for row in detail["price_history"]], [False, False, True])
        self.assertEqual(detail["chart_points"][0]["value"], 20.55)
        self.assertEqual(detail["chart_points"][0]["start"], previous.isoformat())
