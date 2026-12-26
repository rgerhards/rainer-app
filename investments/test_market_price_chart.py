import json
import re
from datetime import date
from decimal import Decimal

from django.urls import reverse

from .models import DepotShare, MarketPrice, Valuation
from .tests import Data


class MarketPriceChartTests(Data):
    isin = "DE0005557508"
    first_day = date(2026, 1, 5)
    last_day = date(2026, 1, 7)

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.user.username = "rainer"
        cls.user.save(update_fields=["username"])

    def test_owner_gets_ordered_closes_separately_from_valuations(self):
        asset = self.asset(isin=self.isin)
        MarketPrice.objects.create(isin=asset.isin, date=self.last_day, close=Decimal("27.25"))
        MarketPrice.objects.create(isin=asset.isin, date=self.first_day, close=Decimal("26.1234"))
        MarketPrice.objects.create(isin="US5949181045", date=self.first_day, close=Decimal("372"))
        Valuation.objects.create(asset=asset, date=self.first_day, value=200, quantity=10)

        self.sign_in()
        response = self.client.get(reverse("investments:asset_detail", args=[asset.pk]))
        self.assertContains(response, 'id="asset-chart-data"')
        self.assertContains(response, "Xetra-Schlusskurse in Euro von EODHD.")
        price_script = re.search(
            rb'<script id="market-price-chart-data" type="application/json">(.*?)</script>',
            response.content,
        )
        self.assertIsNotNone(price_script)
        self.assertEqual(
            [(row["date"], Decimal(row["close"])) for row in json.loads(price_script[1])],
            [("2026-01-05", Decimal("26.1234")), ("2026-01-07", Decimal("27.25"))],
        )
        self.assertEqual(response.context["chart_history"], [
            {"date": "2026-01-05", "value": Decimal("200"), "unit_price": Decimal("20")},
        ])

    def test_single_close_is_available_without_any_valuation(self):
        asset = self.asset(isin=self.isin)
        MarketPrice.objects.create(isin=asset.isin, date=self.first_day, close=Decimal("26.10"))

        self.sign_in()
        response = self.client.get(reverse("investments:asset_detail", args=[asset.pk]))
        self.assertContains(response, 'id="market-price-chart-data"')
        self.assertNotContains(response, 'id="asset-chart-data"')
        self.assertContains(response, "Noch kein Stichtagswert")

    def test_empty_series_and_asset_without_isin(self):
        identified = self.asset(isin=self.isin)
        unidentified = self.asset(name="Ohne ISIN")

        self.sign_in()
        response = self.client.get(reverse("investments:asset_detail", args=[identified.pk]))
        self.assertContains(response, "Für diese ISIN sind noch keine Xetra-Schlusskurse verfügbar.")
        self.assertNotContains(response, 'id="market-price-chart-data"')

        response = self.client.get(reverse("investments:asset_detail", args=[unidentified.pk]))
        self.assertNotContains(response, "Börsenkurs")

    def test_depot_recipient_keeps_valuation_chart_without_market_series(self):
        asset = self.asset(isin=self.isin)
        MarketPrice.objects.create(isin=asset.isin, date=self.first_day, close=Decimal("26.10"))
        Valuation.objects.create(asset=asset, date=self.first_day, value=200, quantity=10)
        DepotShare.objects.create(depot=asset.account, recipient=self.other)

        self.sign_in(self.other_account)
        owner_url = reverse("investments:asset_detail", args=[asset.pk])
        self.assertEqual(self.client.get(owner_url).status_code, 404)

        shared_url = reverse("investments:shared_asset", args=[asset.account_id, asset.pk])
        response = self.client.get(shared_url)
        self.assertContains(response, 'id="asset-chart-data"')
        self.assertNotContains(response, "Börsenkurs")
        self.assertNotContains(response, 'id="market-price-chart-data"')

    def test_other_owner_cannot_see_market_prices_for_same_isin(self):
        asset = self.asset(user=self.other, isin=self.isin)
        MarketPrice.objects.create(isin=asset.isin, date=self.first_day, close=Decimal("26.10"))

        self.sign_in(self.other_account)
        response = self.client.get(reverse("investments:asset_detail", args=[asset.pk]))
        self.assertNotContains(response, "Börsenkurs")
        self.assertNotContains(response, 'id="market-price-chart-data"')
