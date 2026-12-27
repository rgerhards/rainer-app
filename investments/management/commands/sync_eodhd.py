"""Store daily, unadjusted EODHD Xetra closing prices for the supported stocks."""
import json
import os
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth import get_user_model
from core.modules import module_active
from django.db import DatabaseError, transaction
from django.db.models import Max, Q
from django.utils import timezone

from investments.models import Asset, MarketPrice


XETRA_SYMBOLS = {
    "DE000A1EWWW0": "ADS",
    "US09075V1026": "22UA",
    "DE0005552004": "DHL",
    "DE0005557508": "DTE",
    "DE0007314007": "HDD",
    "US5949181045": "MSF",
    "DE0007236101": "SIE",
    "DE000ENER6Y0": "ENR",
    "ES0178430E18": "TNE5",
}
API_URL = "https://eodhd.com/api/eod"
API_TIMEOUT = 15
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
FREE_HISTORY = timedelta(days=365)
UPDATE_OVERLAP = timedelta(days=7)


class PriceImportError(Exception):
    """An import failure with a message safe to log."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_prices(symbol, token, start, end):
    query = urlencode({"api_token": token, "fmt": "json", "period": "d", "from": start, "to": end})
    request = Request(f"{API_URL}/{symbol}.XETRA?{query}", headers={"Accept": "application/json"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=API_TIMEOUT) as response:
            return response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        error.close()
        raise PriceImportError(f"EODHD lieferte HTTP {error.code}.") from None
    except (OSError, HTTPException, ValueError):
        raise PriceImportError("EODHD konnte nicht erreicht werden.") from None


def read_prices(directory, symbol):
    try:
        with (directory / f"{symbol}.json").open("rb") as source:
            return source.read(MAX_RESPONSE_BYTES + 1)
    except OSError:
        raise PriceImportError(f"{symbol}.json konnte nicht gelesen werden.") from None


def parse_prices(content, isin, start, end):
    if len(content) > MAX_RESPONSE_BYTES:
        raise PriceImportError("Die Kursdatei ist zu groß.")
    try:
        rows = json.loads(content, parse_float=Decimal, parse_constant=Decimal)
    except (ValueError, InvalidOperation, RecursionError):
        raise PriceImportError("Die Kursdaten enthalten kein gültiges JSON.") from None
    if not isinstance(rows, list) or not rows:
        raise PriceImportError("Die Kursdaten enthalten keine Tageskurse.")

    observations = []
    seen = set()
    close_field = MarketPrice._meta.get_field("close")
    for row in rows:
        try:
            day = date.fromisoformat(row["date"])
            if day.isoformat() != row["date"] or not start <= day <= end or day in seen:
                raise ValueError
            value = row["close"]
            if type(value) not in (int, Decimal):
                raise ValueError
            close = Decimal(value)
            if not close.is_finite() or close <= 0:
                raise ValueError
            close_field.run_validators(close)
        except (KeyError, TypeError, ValueError, ValidationError):
            raise PriceImportError("Die Kursdaten enthalten einen ungültigen oder doppelten Tageskurs.") from None
        observations.append(MarketPrice(isin=isin, date=day, close=close))
        seen.add(day)
    return observations


class Command(BaseCommand):
    help = "Importiert die unbereinigten Xetra-Schlusskurse in Euro für unterstützte Aktien im Depot von rainer."

    def add_arguments(self, parser):
        parser.add_argument("--input-dir", type=Path, help="Verzeichnis mit geprüften EODHD-Dateien (<Ticker>.json).")

    def handle(self, *args, **options):
        if not module_active(get_user_model().objects.filter(username="rainer").first(), "investments"):
            self.stdout.write("Geldanlagen sind deaktiviert.")
            return
        directory = options["input_dir"]
        today = timezone.localdate()
        active_isins = set(
            Asset.objects.filter(
                Q(closed_on__isnull=True) | Q(closed_on__gt=today),
                Q(account__closed_on__isnull=True) | Q(account__closed_on__gt=today),
                owner__username="rainer",
                account__owner__username="rainer",
                asset_class=Asset.AssetClass.STOCK,
                isin__in=XETRA_SYMBOLS,
            ).values_list("isin", flat=True).order_by().distinct()
        )
        if not active_isins:
            self.stdout.write("Keine unterstützten aktiven Aktien gefunden.")
            return

        earliest = today - FREE_HISTORY
        latest = {}
        token = None
        if directory is None:
            token = os.environ.get("EODHD_API_TOKEN", "").strip()
            if not token:
                raise CommandError("EODHD_API_TOKEN fehlt.")
            latest = dict(
                MarketPrice.objects.filter(isin__in=active_isins, date__lte=today)
                .values("isin").annotate(latest=Max("date")).values_list("isin", "latest")
            )

        failed = 0
        for isin, symbol in XETRA_SYMBOLS.items():
            if isin not in active_isins:
                continue
            try:
                if directory is None:
                    start = max(earliest, latest.get(isin, earliest) - UPDATE_OVERLAP)
                    content = fetch_prices(symbol, token, start, today)
                else:
                    start = date.min
                    content = read_prices(directory, symbol)
                observations = parse_prices(content, isin, start, today)
                with transaction.atomic():
                    MarketPrice.objects.bulk_create(
                        observations, update_conflicts=True, unique_fields=["isin", "date"], update_fields=["close"]
                    )
            except PriceImportError as error:
                self.stderr.write(f"{symbol}.XETRA: {error}")
                failed += 1
            except DatabaseError:
                self.stderr.write(f"{symbol}.XETRA: Die Tageskurse konnten nicht gespeichert werden.")
                failed += 1
            else:
                self.stdout.write(f"{symbol}.XETRA: {len(observations)} Tageskurse verarbeitet.")
        if failed:
            raise CommandError(f"Der Kursimport ist bei {failed} von {len(active_isins)} Aktien fehlgeschlagen.")
