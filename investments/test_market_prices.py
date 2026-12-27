import os
from datetime import date
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from core.tests.profiles import full_account

from .management.commands import sync_eodhd
from .models import Asset, Depot, Institution, MarketPrice


TODAY = date(2026, 12, 23)
ADS = "DE000A1EWWW0"
DTE = "DE0005557508"
MSF = "US5949181045"


class MarketPriceImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.rainer = create(username="rainer")
        full_account(user=cls.rainer)
        cls.other = create(username="others")

    def setUp(self):
        patch = mock.patch.object(sync_eodhd.timezone, "localdate", return_value=TODAY)
        patch.start()
        self.addCleanup(patch.stop)
        self.stdout = StringIO()
        self.stderr = StringIO()

    def asset(self, isin=ADS, name="Aktie", owner=None, depot=None, **options):
        owner = owner or self.rainer
        if depot is None:
            bank, _ = Institution.objects.get_or_create(owner=owner, name="Bank")
            depot, _ = Depot.objects.get_or_create(owner=owner, institution=bank, name="Depot")
        return Asset.objects.create(
            owner=owner, account=depot, name=name, isin=isin,
            asset_class=options.pop("asset_class", Asset.AssetClass.STOCK), **options
        )

    def sync(self, *args):
        call_command("sync_eodhd", *args, stdout=self.stdout, stderr=self.stderr)

    def test_selects_only_supported_open_stocks_of_rainer_and_deduplicates(self):
        self.asset()
        self.asset(name="Gleiche ISIN")
        self.asset(DTE, name="Anderes Konto", owner=self.other)
        self.asset(DTE, name="ETF", asset_class=Asset.AssetClass.ETF)
        self.asset(DTE, name="Verkauft", closed_on=TODAY)
        self.asset("US0378331005", name="Nicht in der Liste")
        bank = Institution.objects.get(owner=self.rainer)
        closed_depot = Depot.objects.create(owner=self.rainer, institution=bank, name="Aufgelöst", closed_on=TODAY)
        self.asset(DTE, depot=closed_depot)

        payload = b'[{"date":"2026-12-22","close":169.82125,"adjusted_close":121.00}]'
        with (
            mock.patch.dict(os.environ, {"EODHD_API_TOKEN": "import-token"}),
            mock.patch.object(sync_eodhd, "fetch_prices", return_value=payload) as fetch,
        ):
            self.sync()
        fetch.assert_called_once_with("ADS", "import-token", date(2025, 12, 23), TODAY)
        self.assertEqual(MarketPrice.objects.get(isin=ADS).close, Decimal("169.82125"))

    def test_api_sync_overlaps_previous_rows_and_preserves_older_history(self):
        self.asset()
        MarketPrice.objects.create(isin=ADS, date=date(2025, 12, 20), close=120)
        MarketPrice.objects.create(isin=ADS, date=date(2026, 12, 21), close=160)
        payload = b'[{"date":"2026-12-21","close":170},{"date":"2026-12-23","close":175}]'
        with (
            mock.patch.dict(os.environ, {"EODHD_API_TOKEN": "import-token"}),
            mock.patch.object(sync_eodhd, "fetch_prices", return_value=payload) as fetch,
        ):
            self.sync()
        fetch.assert_called_once_with("ADS", "import-token", date(2026, 12, 14), TODAY)
        prices = MarketPrice.objects.filter(isin=ADS).order_by("date").values_list("close", flat=True)
        self.assertEqual(list(prices), [120, 170, 175])

    def test_offline_import_is_idempotent_and_does_not_require_a_token(self):
        self.asset()
        with (
            TemporaryDirectory() as input_dir,
            mock.patch.dict(os.environ, {"EODHD_API_TOKEN": ""}),
            mock.patch.object(sync_eodhd, "fetch_prices") as fetch,
        ):
            source = Path(input_dir) / "ADS.json"
            source.write_bytes(b'[{"date":"2021-12-30","close":100.5}]')
            self.sync("--input-dir", input_dir)
            source.write_bytes(b'[{"date":"2021-12-30","close":101.5}]')
            self.sync("--input-dir", input_dir)
        fetch.assert_not_called()
        self.assertEqual(MarketPrice.objects.get(isin=ADS).close, Decimal("101.5"))

    def test_offline_partial_failure_keeps_successes_and_rejects_an_entire_invalid_series(self):
        self.asset()
        self.asset(DTE, name="Telekom")
        self.asset(MSF, name="Microsoft")
        broken = b'[{"date":"2026-12-21","close":170},{"date":"2026-12-22","close":NaN}]'
        with TemporaryDirectory() as input_dir:
            (Path(input_dir) / "ADS.json").write_bytes(broken)
            (Path(input_dir) / "DTE.json").write_bytes(b'[{"date":"2026-12-22","close":24}]')
            with self.assertRaisesMessage(CommandError, "bei 2 von 3 Aktien fehlgeschlagen"):
                self.sync("--input-dir", input_dir)
        self.assertEqual(MarketPrice.objects.get().isin, DTE)
        self.assertIn("ADS.XETRA", self.stderr.getvalue())
        self.assertIn("MSF.XETRA", self.stderr.getvalue())

    def test_missing_api_token_fails_before_network_request(self):
        self.asset()
        with (
            mock.patch.dict(os.environ, {"EODHD_API_TOKEN": ""}),
            mock.patch.object(sync_eodhd, "fetch_prices") as fetch,
            self.assertRaisesMessage(CommandError, "EODHD_API_TOKEN fehlt"),
        ):
            self.sync()
        fetch.assert_not_called()

    def test_api_request_uses_fixed_https_endpoint_and_rejects_redirect_without_logging_url(self):
        self.asset()
        token = "private&token"
        opener = mock.Mock()
        redirect_url = "https://different.example/"
        opener.open.side_effect = HTTPError(
            f"https://eodhd.com/?api_token={token}", 302, token, {"Location": redirect_url}, BytesIO(token.encode())
        )
        with (
            mock.patch.dict(os.environ, {"EODHD_API_TOKEN": token}),
            mock.patch.object(sync_eodhd, "build_opener", return_value=opener) as build_opener,
            self.assertRaises(CommandError) as error,
        ):
            self.sync()
        request = opener.open.call_args.args[0]
        url = urlsplit(request.full_url)
        self.assertEqual((url.scheme, url.netloc, url.path), ("https", "eodhd.com", "/api/eod/ADS.XETRA"))
        self.assertEqual(
            parse_qs(url.query),
            {"api_token": [token], "fmt": ["json"], "period": ["d"], "from": ["2025-12-23"], "to": ["2026-12-23"]},
        )
        handler = build_opener.call_args.args[0]
        self.assertIsNone(handler.redirect_request(request, None, 302, "", {}, redirect_url))
        self.assertIn("HTTP 302", self.stderr.getvalue())
        self.assertNotIn(token, self.stdout.getvalue() + self.stderr.getvalue() + str(error.exception))
        self.assertFalse(MarketPrice.objects.exists())
