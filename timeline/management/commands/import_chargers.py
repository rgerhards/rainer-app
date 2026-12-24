"""Refresh public German charging sites from the Bundesnetzagentur CSV."""

import csv
from datetime import date
import io
from pathlib import Path
import re
import tempfile
from urllib.request import urlopen

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from timeline.ev_models import ChargingSite


SOURCE = "https://www.bundesnetzagentur.de/Ladesaeulenkarte"
CSV_URL = re.compile(
    rb'https://data\.bundesnetzagentur\.de/Bundesnetzagentur/DE/Fachthemen/ElektrizitaetundGas/'
    rb'E-Mobilitaet/Ladesaeulenregister_BNetzA_[0-9-]+\.csv'
)
MAX_DOWNLOAD = 150_000_000


def download(target):
    with urlopen(SOURCE, timeout=20) as page:
        link = CSV_URL.search(page.read(3_000_000))
    if not link:
        raise CommandError("Kein aktueller CSV-Download im Ladesäulenregister gefunden.")
    with urlopen(link.group().decode("ascii"), timeout=60) as response:
        while chunk := response.read(256 * 1024):
            if target.tell() + len(chunk) > MAX_DOWNLOAD:
                raise CommandError("Das Register überschreitet das Größenlimit.")
            target.write(chunk)
        length = response.headers.get("Content-Length")
        if length and target.tell() != int(length):
            raise CommandError("Der Download ist unvollständig.")
    target.seek(0)


def number(value):
    return float(value.strip().replace(",", "."))


def connector_name(raw):
    for fragment, label in (("CCS", "CCS"), ("CHAdeMO", "CHAdeMO"), ("Typ 2", "Typ 2"),
                            ("Schuko", "Schuko"), ("MCS", "MCS")):
        if fragment in raw:
            return label
    return raw.strip()[:70]


def point(row, suffix):
    # A point can advertise several cables with different ratings, but
    # only one car can use it at a time.
    types = row["Steckertypen" + suffix].split(";")
    ratings = row["Nennleistung Stecker" + suffix].split(";")
    if len(types) != len(ratings):
        raise ValueError("Steckertypen und Leistungen passen nicht zusammen.")
    connectors = {}
    dc_kw = 0
    for raw, value in zip(types, ratings):
        kw = number(value)
        if not 0 < kw <= 5000 or not raw.strip():
            raise ValueError("Ungültige Steckerangaben.")
        name = connector_name(raw)
        connectors[name] = max(connectors.get(name, 0), kw)
        if raw.strip().startswith("DC"):
            dc_kw = max(dc_kw, kw)
    return {
        "kw": max(connectors.values()), "connector": " / ".join(connectors),
        "dc": dc_kw > 0, "dc_kw": dc_kw, "ratings": connectors,
    }


def parse(source):
    rows = csv.reader(source, delimiter=";")
    stamp = None
    for i, header in enumerate(rows):
        if i >= 30:
            raise CommandError("Kopfzeile des Ladesäulenregisters fehlt.")
        if header and header[0] == "Ladeeinrichtungs-ID":
            break
        if header and (match := re.search(r"Aktualisierung vom:\s*(\d{2})\.(\d{2})\.(\d{4})", header[0])):
            day, month, year = map(int, match.groups())
            stamp = date(year, month, day)
    else:
        raise CommandError("Ladesäulenregister ist leer.")
    required = {"Ladeeinrichtungs-ID", "Betreiber", "Straße", "Hausnummer", "Ort", "Postleitzahl",
                "Breitengrad", "Längengrad", "Status", "Anzahl Ladepunkte", "Steckertypen1",
                "Nennleistung Stecker1"}
    if not stamp or not required.issubset(header):
        raise CommandError("Datum oder Spalten des Ladesäulenregisters fehlen.")
    for values in rows:
        if not values:
            continue
        row = dict(zip(header, values, strict=True))
        if row["Status"] != "In Betrieb":
            continue
        try:
            lat, lon = number(row["Breitengrad"]), number(row["Längengrad"])
            count = int(row["Anzahl Ladepunkte"])
            if not (47 <= lat <= 56 and 5 <= lon <= 16 and 1 <= count <= 12):
                raise ValueError
            points = [point(row, str(n + 1)) for n in range(count)]
            if not row["Ladeeinrichtungs-ID"].strip() or not row["Betreiber"].strip():
                raise ValueError
        except (ValueError, KeyError):
            yield None
            continue
        yield ChargingSite(
            source_id=row["Ladeeinrichtungs-ID"].strip(), operator=row["Betreiber"].strip()[:256],
            street=(row["Straße"].strip() + " " + row["Hausnummer"].strip()).strip()[:256],
            postcode=row["Postleitzahl"].strip(), city=row["Ort"].strip()[:160],
            latitude=lat, longitude=lon, points=points, data_date=stamp,
        )


@transaction.atomic
def replace(source, minimum):
    previous = ChargingSite.objects.count()
    count = skipped = points = 0
    batch = []
    seen = set()
    ChargingSite.objects.all().delete()
    for site in parse(source):
        if site is None or site.source_id in seen:
            skipped += 1
            continue
        seen.add(site.source_id)
        count += 1
        points += len(site.points)
        batch.append(site)
        if len(batch) == 1000:
            ChargingSite.objects.bulk_create(batch)
            batch.clear()
    if count < max(minimum, previous * .8) or skipped > count * .02:
        raise CommandError("Register unvollständig. Bisherige Daten bleiben erhalten.")
    if batch:
        ChargingSite.objects.bulk_create(batch)
    return count, points, skipped


class Command(BaseCommand):
    help = "Öffentliche Ladepunkte aus dem deutschen Ladesäulenregister aktualisieren."

    def add_arguments(self, parser):
        parser.add_argument("--csv", type=Path, help="Lokale CSV statt Download von Bundesnetzagentur.de")

    def handle(self, *args, **options):
        with tempfile.TemporaryFile() as temp:
            path = options["csv"]
            try:
                if not path:
                    download(temp)
                with (path.open("r", encoding="utf-8-sig", newline="") if path else
                      io.TextIOWrapper(temp, encoding="utf-8-sig", newline="")) as source:
                    count, points, skipped = replace(source, minimum=100_000)
            except (OSError, ValueError, csv.Error) as exc:
                raise CommandError("Ladesäulenregister konnte nicht eingelesen werden.") from exc
        self.stdout.write(
            f"{count} Einrichtungen mit {points} Ladepunkten aus Bundesnetzagentur.de. "
            f"{skipped} doppelte oder unplausible Einrichtungen übersprungen."
        )
