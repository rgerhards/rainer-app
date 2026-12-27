import hashlib
import json
import math
from contextlib import nullcontext
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from io import BytesIO
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Max
from openpyxl import load_workbook

from inflation.models import InflationObservation
from inflation.sources import GERMANY_REPORT, HISTORICAL_REPORT, SERIES


EUROSTAT_URL = (
    "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr?"
    + urlencode({
        "lang": "en", "freq": "M", "geo": "EA", "coicop18": "TOTAL",
        "unit": ["I25", "RCH_A"], "sinceTimePeriod": "1999-01",
    }, doseq=True)
)
EURO_START = date(1999, 1, 1)
EURO_MIN_END = date(2025, 12, 1)
MONTHS = (
    "Januar", "Februar", "März", "April", "Mai", "Juni",
    "Juli", "August", "September", "Oktober", "November", "Dezember",
)
GERMANY_ARCHIVE = (
    GERMANY_REPORT + ".xlsx?__blob=publicationFile&v=29",
    "8c728e44fa400d762009fa34507a34e1fee3947641d2579484d7d040763b11f4",
)
HISTORICAL_ARCHIVE = (
    HISTORICAL_REPORT + ".xlsx?__blob=publicationFile&v=5",
    "f0f9f41382b064d377c22662618fda4061da085ee1cb0836133d3e89be406147",
)


def fetch(url):
    request = Request(url, headers={"User-Agent": "Rainer-App inflation import/1.0"})
    with urlopen(request, timeout=30) as response:
        payload = response.read(4_000_001)
    if len(payload) > 4_000_000:
        raise ValueError(f"Unerwartet große Quelldatei: {url}")
    return payload


def observation(series, month, index, rate=None, flag=""):
    index = Decimal(str(index))
    rate = Decimal(str(rate)) if rate is not None else None
    if not index.is_finite() or not 0 < index < 10_000:
        raise ValueError(f"Ungültiger Index für {series}, {month}")
    if rate is not None and (not rate.is_finite() or not -100 < rate < 10_000):
        raise ValueError(f"Ungültige Rate für {series}, {month}")
    if not isinstance(flag, str) or len(flag) > 32:
        raise ValueError(f"Ungültiges Quellenkennzeichen für {series}, {month}")
    return InflationObservation(
        series=series, month=month, index_value=index, yoy_percent=rate, source_flag=flag,
    )


def check_months(series, months, start, end):
    expected = {
        date(y, m, 1)
        for y in range(start.year, end.year + 1)
        for m in range(1, 13)
        if start <= date(y, m, 1) <= end
    }
    if set(months) != expected or len(months) != len(expected):
        raise ValueError(f"Unerwartete Monatsabdeckung für {series} ({start:%Y-%m} bis {end:%Y-%m})")


def eurostat_observations(payload):
    dimensions = payload["dimension"]
    expected_codes = {
        "freq": {"M"}, "unit": {"I25", "RCH_A"}, "coicop18": {"TOTAL"}, "geo": {"EA"},
    }
    order = payload["id"]
    if len(order) != 5 or set(order) != {*expected_codes, "time"}:
        raise ValueError("Unerwartete Eurostat-Dimensionen")
    positions = {key: dimensions[key]["category"]["index"] for key in order}
    for key, codes in expected_codes.items():
        if set(positions[key]) != codes:
            raise ValueError(f"Unerwartete Eurostat-Kategorie: {key}")
    sizes = [len(positions[key]) for key in order]
    if sizes != payload["size"] or any(
        set(positions[key].values()) != set(range(size)) for key, size in zip(order, sizes)
    ):
        raise ValueError("Ungültige Eurostat-Kategoriepositionen")
    strides = {key: math.prod(sizes[i + 1:]) for i, key in enumerate(order)}
    values = payload["value"]
    statuses = payload.get("status", {})
    rows = []
    for period, position in positions["time"].items():
        index_key = str(positions["unit"]["I25"] * strides["unit"] + position * strides["time"])
        rate_key = str(positions["unit"]["RCH_A"] * strides["unit"] + position * strides["time"])
        index, rate = values.get(index_key), values.get(rate_key)
        if index is None and rate is None:
            continue
        if index is None or rate is None:
            raise ValueError(f"Unvollständiges Eurostat-Monatspaar für {period}")
        flags = dict.fromkeys(filter(None, (statuses.get(index_key), statuses.get(rate_key))))
        rows.append(observation("euro_area", date.fromisoformat(period + "-01"), index, rate, " / ".join(flags)))

    last = max((row.month for row in rows), default=EURO_START)
    if last < EURO_MIN_END:
        raise ValueError("Eurostat-Quelle endet vor Dezember 2025")
    check_months("euro_area", [row.month for row in rows], EURO_START, last)
    return sorted(rows, key=lambda row: row.month)


def archive_series(sheet, series, key, start, end, rate_breaks=()):
    rows = {}
    for *columns, year, month, value in sheet.iter_rows(min_row=2, values_only=True):
        if tuple(columns) != key or value == "-":
            continue
        period = date(year, MONTHS.index(month) + 1, 1)
        if not start <= period <= end:
            continue
        if period in rows:
            raise ValueError(f"Doppelter Destatis-Monat für {series}: {period}")
        rows[period] = observation(series, period, value)
    check_months(series, rows, start, end)

    for period, row in rows.items():
        previous = rows.get(period.replace(year=period.year - 1))
        if previous is not None and period.year not in rate_breaks:
            rate = (row.index_value / previous.index_value - 1) * 100
            row.yoy_percent = rate.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return [rows[month] for month in sorted(rows)]


def destatis_observations():
    germany_end = date(2001, 12, 1)
    historical_end = date(1999, 12, 1)
    def workbook(url, expected_hash):
        payload = fetch(url)
        if hashlib.sha256(payload).hexdigest() != expected_hash:
            raise ValueError(f"Destatis-Datei weicht von der geprüften Archivfassung ab: {url}")
        return load_workbook(BytesIO(payload), read_only=True, data_only=True)

    national = workbook(*GERMANY_ARCHIVE)
    try:
        rows = archive_series(
            national["csv-611xx-03"], "germany",
            ("Verbraucherpreisindex für Deutschland", "Deutschland",
             "Verbraucherpreisindex", "Verbraucherpreisindex", "2020=100"),
            date(1991, 1, 1), germany_end,
        )
    finally:
        national.close()

    regional = workbook(*HISTORICAL_ARCHIVE)
    try:
        statistic = "Preisindex für die Lebenshaltung"
        west = "Früheres Bundesgebiet"
        households = "Alle privaten Haushalte"
        west_sheet = regional["csv-611xx-b03"]
        rows.extend(archive_series(
            west_sheet, "west_germany", (statistic, west, households, "1995=100"),
            date(1962, 1, 1), historical_end,
        ))
        rows.extend(archive_series(
            regional["csv-611xx-b06"], "east_germany",
            (statistic, "Neue Länder und Berlin-Ost", households, "1995=100"),
            date(1990, 7, 1), historical_end,
        ))
        rows.extend(archive_series(
            west_sheet, "west_middle_income",
            (statistic, west, "4-Personen-Haushalte von Arbeitern und Angestellten "
             "mit mittlerem Einkommen", "1995=100"),
            date(1948, 6, 1), historical_end,
            rate_breaks={period.year for period in SERIES["west_middle_income"].index_breaks},
        ))
    finally:
        regional.close()
    return rows


class Command(BaseCommand):
    help = "Importiert die amtlichen monatlichen Inflationsreihen von Eurostat und Destatis."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Quellen prüfen, ohne zu speichern.")
        parser.add_argument("--eurostat-only", action="store_true", help="Nur den Euroraum aktualisieren.")

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        try:
            archived = [] if options["eurostat_only"] else destatis_observations()
            with nullcontext() if dry_run else transaction.atomic():
                if not dry_run and connection.vendor == "postgresql":
                    # Serialize the live download and write, including revisions to the same month.
                    with connection.cursor() as cursor:
                        table = connection.ops.quote_name(InflationObservation._meta.db_table)
                        cursor.execute(f"LOCK TABLE {table} IN SHARE ROW EXCLUSIVE MODE")
                payload = json.loads(fetch(EUROSTAT_URL), parse_float=Decimal)
                euro_area = eurostat_observations(payload)
                rows = euro_area + archived
                if not dry_run:
                    self.save(euro_area[-1].month, rows)
        except (URLError, OSError, ArithmeticError, ValueError, TypeError, KeyError) as exc:
            raise CommandError(f"Inflationsimport abgebrochen: {exc}") from exc

        for series in dict.fromkeys(row.series for row in rows):
            months = [row.month for row in rows if row.series == series]
            self.stdout.write(f"{series}: {len(months)} Monate ({min(months):%Y-%m} bis {max(months):%Y-%m})")
        status = "geprüft, ohne zu speichern" if dry_run else "gespeichert"
        self.stdout.write(self.style.SUCCESS(f"{len(rows)} Monatswerte {status}. Eurostat: {payload.get('updated', '–')}"))

    def save(self, last_month, rows):
        latest = InflationObservation.objects.filter(series="euro_area").aggregate(
            latest=Max("month"),
        )["latest"]
        if latest is not None and latest > last_month:
            raise CommandError("Eurostat-Quelle endet vor dem bereits gespeicherten Stand.")
        InflationObservation.objects.bulk_create(
            rows,
            update_conflicts=True,
            unique_fields=["series", "month"],
            update_fields=["index_value", "yoy_percent", "source_flag"],
            batch_size=500,
        )
