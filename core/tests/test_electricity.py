from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.db import OperationalError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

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

    def test_price_route_requires_login_and_page_requests_do_not_fetch(self):
        url = reverse("electricity_price_history")
        self.assertEqual(self.client.get(url, secure=True).status_code, 302)
        user = get_user_model().objects.create_user("energy-test")
        account = Account.objects.create(user=user)
        self.client.force_login(user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()
        with patch("core.electricity._fetch_dataset") as electricity, patch("core.gas_storage.urlopen") as gas:
            self.assertTemplateUsed(self.client.get(url, secure=True), "electricity/price_history.html")
            self.assertTemplateUsed(self.client.get(reverse("home"), secure=True), "dashboard.html")
        electricity.assert_not_called()
        gas.assert_not_called()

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
