from datetime import datetime
from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase, override_settings

from core.electricity import API_TIMEOUT_SECONDS, _fetch_dataset, _latest_rows, electricity_dashboard, parse_market_document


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
