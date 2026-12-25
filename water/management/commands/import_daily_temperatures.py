"""Übernimmt Tagesmitteltemperaturen aus einem Dump der Wettertabelle."""
from argparse import FileType
from datetime import datetime

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from water.sqldump import DumpError, load, require
from water.temperatures import store, to_mean


class Command(BaseCommand):
    help = "Importiert Tagesmitteltemperaturen aus einem mysqldump. Ohne --apply nur eine Vorschau."

    def add_arguments(self, parser):
        parser.add_argument("file", type=FileType("rb"), help="SQL-Dump oder - für die Standardeingabe.")
        parser.add_argument("--table", default="std_daily")
        parser.add_argument("--date-column", default="datum")
        parser.add_argument("--value-column", default="temp_avg")
        parser.add_argument("--apply", action="store_true", help="Temperaturen speichern.")

    def handle(self, *args, **options):
        date_column, value_column = options["date_column"], options["value_column"]
        try:
            columns, rows = load(options["file"], options["table"])
            require(columns, (date_column, value_column))
        except DumpError as error:
            raise CommandError(str(error)) from None
        days = {}
        for number, row in enumerate(rows, 1):
            if row[value_column] is None:
                continue
            try:
                day = datetime.fromisoformat(row[date_column]).date()
                mean = to_mean(row[value_column])
            except (TypeError, ValueError):
                raise CommandError(f"Zeile {number}: Datum oder Temperatur ist ungültig.") from None
            if day in days:
                raise CommandError(f"Zeile {number}: Der Tag kommt mehrfach vor.")
            days[day] = mean
        if not days:
            raise CommandError("Der Dump enthält keine Temperaturen.")
        self.stdout.write(f"{len(days)} Tage gelesen, {min(days)} bis {max(days)}, ohne Wert: {len(rows) - len(days)}")
        if not options["apply"]:
            self.stdout.write("Vorschau, nichts gespeichert.")
            return
        with transaction.atomic():
            store(days)
        self.stdout.write("Import gespeichert.")
