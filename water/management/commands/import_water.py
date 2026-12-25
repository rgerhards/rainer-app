"""Übernimmt die Ablesungen aus einem Dump der alten Tabelle ``wasser``."""
from argparse import FileType
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from water.models import Reading, WaterMeter
from water.sqldump import DumpError, load, require

MARKS = {"pool": "pool", "zisterne": "cistern", "giessen": "watering"}
FIELDS = ("value", "pool", "cistern", "watering", "note")


def parse_rows(rows, owner):
    readings = {}
    for number, row in enumerate(rows, 1):
        try:
            # Die alte Tabelle speichert Ortszeit ohne Zeitzone.
            # In UTC bleiben Zeitpunkte auch bei der Zeitumstellung vergleichbar.
            at = timezone.make_aware(datetime.fromisoformat(row["datum"])).astimezone(UTC)
            marks = {field: {"0": False, "1": True}[row[name]] for name, field in MARKS.items()}
            reading = Reading(owner=owner, measured_at=at, value=Decimal(row["reading"]),
                              note=row["bemerkung"] or "", **marks)
            reading.clean_fields(exclude=["owner"])
        except (InvalidOperation, KeyError, OverflowError, TypeError, ValueError):
            raise CommandError(f"Zeile {number}: Datum, Zählerstand oder Marke ist nicht lesbar.") from None
        except ValidationError as error:
            raise CommandError(f"Zeile {number}: ungültige Angabe in {', '.join(error.message_dict)}.") from None
        if at in readings:
            raise CommandError(f"Zeile {number}: Der Zeitpunkt kommt mehrfach vor.")
        readings[at] = reading
    return readings


class Command(BaseCommand):
    help = "Importiert Wasserablesungen aus einem mysqldump. Ohne --apply nur eine Vorschau."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("file", type=FileType("rb"), help="SQL-Dump oder - für die Standardeingabe.")
        parser.add_argument("--table", default="wasser")
        parser.add_argument("--apply", action="store_true", help="Ablesungen speichern.")
        parser.add_argument("--overwrite", action="store_true",
                            help="Abweichende vorhandene Ablesungen durch den Dump ersetzen.")

    def handle(self, *args, **options):
        owner = get_user_model().objects.filter(username=options["username"], account__emergency=False).first()
        if owner is None:
            raise CommandError("Dieses persönliche Konto gibt es nicht.")
        try:
            columns, rows = load(options["file"], options["table"])
            require(columns, ("datum", "reading", *MARKS, "bemerkung"))
        except DumpError as error:
            raise CommandError(str(error)) from None
        readings = parse_rows(rows, owner)
        if not readings:
            raise CommandError("Der Dump enthält keine Ablesungen.")

        with transaction.atomic():
            stored = {
                reading.measured_at: reading
                for reading in Reading.objects.select_for_update().filter(owner=owner, measured_at__in=readings)
            }
            new = [reading for at, reading in readings.items() if at not in stored]
            changed = []
            for at, current in stored.items():
                if any(getattr(current, field) != getattr(readings[at], field) for field in FIELDS):
                    for field in FIELDS:
                        setattr(current, field, getattr(readings[at], field))
                    changed.append(current)

            ordered = [readings[at] for at in sorted(readings)]
            drops = [
                f"{timezone.localtime(after.measured_at):%Y-%m-%d}"
                for before, after in zip(ordered, ordered[1:]) if after.value < before.value
            ]
            span = " bis ".join(f"{timezone.localtime(item.measured_at):%Y-%m-%d}" for item in (ordered[0], ordered[-1]))
            self.stdout.write(f"{len(ordered)} Zeilen gelesen, {span}")
            self.stdout.write(f"Neu: {len(new)}, unverändert: {len(stored) - len(changed)}, abweichend: {len(changed)}")
            self.stdout.write(f"Rückgänge des Zählerstands: {', '.join(drops) or 'keine'}")
            if changed and options["apply"] and not options["overwrite"]:
                raise CommandError("Vorhandene Ablesungen weichen ab. Nichts gespeichert. --overwrite übernimmt den Dump.")
            if not options["apply"]:
                self.stdout.write("Vorschau, nichts gespeichert.")
                return
            meters = list(WaterMeter.objects.filter(owner=owner).defer("photo"))
            for reading in new:
                reading.meter = next((meter for meter in meters
                                      if (meter.installed_at is None or meter.installed_at <= reading.measured_at)
                                      and (meter.removed_at is None or reading.measured_at < meter.removed_at)), None)
            Reading.objects.bulk_create(new)
            Reading.objects.bulk_update(changed, FIELDS, batch_size=500)
        self.stdout.write("Import gespeichert.")
