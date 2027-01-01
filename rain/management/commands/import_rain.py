"""Übernimmt die Messungen aus einem Dump der alten Tabelle ``wetter.regen_manuell``."""
from argparse import FileType
from datetime import datetime
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import Account
from rain.models import SNOW_SWITCH, Measurement
from water.sqldump import DumpError, load, require

COLUMNS = ("zeit_messung", "messwert", "bemerkung", "schnee_cm", "liegt_schnee")
FIELDS = ("measured_at", "amount", "snow_depth", "snow_cover", "new_snow", "note")


def _optional(text):
    return None if text is None else Decimal(text)


def parse_row(row, owner):
    local = datetime.fromisoformat(row["zeit_messung"])
    if local.tzinfo is not None:
        raise ValueError
    first, second = _optional(row["schnee_cm"]), _optional(row["liegt_schnee"])
    if local.date() < SNOW_SWITCH:
        depth, new_snow, cover = second, first, bool(second)
    else:
        if second not in (None, 0, 1):
            raise ValueError  # Hier steht nur ein Kennzeichen; anderes wäre geraten.
        depth, new_snow, cover = first, None, bool(first or second)
    # Die alte Tabelle speichert Ortszeit ohne Zeitzone.
    measurement = Measurement(
        owner=owner, measured_at=timezone.make_aware(local), legacy_at=local.isoformat(),
        amount=Decimal(row["messwert"]), snow_depth=depth, snow_cover=cover, new_snow=new_snow,
        note=row["bemerkung"] or "",
    )
    measurement.clean_fields(exclude=["owner"])
    if len(measurement.note) > 2000:
        raise ValueError
    return measurement


def parse_rows(rows, owner):
    found, seen, bad = {}, set(), []
    for number, row in enumerate(rows, 1):
        try:
            item = parse_row(row, owner)
            if item.measured_at in seen:
                raise ValueError
        except (InvalidOperation, OverflowError, TypeError, ValueError, ValidationError):
            bad.append(number)
            continue
        seen.add(item.measured_at)
        found[item.legacy_at] = item
    if bad:
        shown = ", ".join(map(str, bad[:20])) + (" …" if len(bad) > 20 else "")
        raise CommandError(f"{len(bad)} Zeilen sind nicht lesbar, außerhalb der Grenzen oder doppelt: {shown}. "
                           "Nichts gespeichert.")
    return found


class Command(BaseCommand):
    help = "Importiert Regen und Schnee aus einem mysqldump. Ohne --apply nur eine Vorschau."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("file", type=FileType("rb"), help="SQL-Dump oder - für die Standardeingabe.")
        parser.add_argument("--table", default="regen_manuell")
        parser.add_argument("--apply", action="store_true", help="Messungen speichern.")

    def handle(self, *args, **options):
        owner = get_user_model().objects.filter(username=options["username"], account__emergency=False).first()
        if owner is None:
            raise CommandError("Dieses persönliche Konto gibt es nicht.")
        try:
            columns, rows = load(options["file"], options["table"])
            require(columns, COLUMNS)
        except DumpError as error:
            raise CommandError(str(error)) from None
        found = parse_rows(rows, owner)
        if not found:
            raise CommandError("Der Dump enthält keine Messungen.")

        with transaction.atomic():
            Account.objects.select_for_update().get(user_id=owner.pk)
            stored = {row.legacy_at: row for row in
                      Measurement.objects.select_for_update().filter(owner=owner, legacy_at__isnull=False)}
            new = [item for key, item in found.items() if key not in stored]
            changed, edited = [], 0
            for key, current in stored.items():
                if current.version > 1:
                    edited += 1  # In der App geändert oder gelöscht: Dieser Stand gilt.
                elif key in found and any(getattr(current, name) != getattr(found[key], name) for name in FIELDS):
                    for name in FIELDS:
                        setattr(current, name, getattr(found[key], name))
                    changed.append(current)
            missing = sum(key not in found for key in stored)

            others = list(Measurement.objects.visible(owner).exclude(legacy_at__in=found, version=1))
            taken = {row.measured_at for row in others}
            clashes = sorted(item.measured_at for item in new if item.measured_at in taken)
            own_days = {timezone.localdate(row.measured_at) for row in others if row.legacy_at is None}
            same_day = sorted({timezone.localdate(item.measured_at) for item in new} & own_days)

            moved = sorted({item.legacy_at[:10] for item in new}
                           & {key[:10] for key in stored if key not in found})

            days = sorted(key[:10] for key in found)
            self.stdout.write(f"{len(found)} Zeilen gelesen, {days[0]} bis {days[-1]}")
            self.stdout.write(f"Neu: {len(new)}, im Dump geändert: {len(changed)}, "
                              f"in der App geändert und deshalb behalten: {edited}")
            self.stdout.write(f"Früher übernommen, aber nicht mehr im Dump: {missing}")
            self.stdout.write("Uhrzeit in phpMyAdmin vermutlich geändert, würde doppelt angelegt: "
                              + (", ".join(moved) or "keine"))
            snow = [item for item in found.values() if item.snow_text]
            self.stdout.write(f"Mit Schnee: {len(snow)}, davon nach alter Spaltenbedeutung: "
                              f"{sum(item.legacy_at < SNOW_SWITCH.isoformat() for item in snow)}")
            self.stdout.write("Am selben Tag auch in der App erfasst: "
                              + (", ".join(map(str, same_day)) or "keine"))
            if clashes:
                raise CommandError("Zu diesen Zeitpunkten gibt es in der App bereits eine eigene Messung: "
                                   + ", ".join(f"{timezone.localtime(at):%Y-%m-%d %H:%M}" for at in clashes[:20])
                                   + ". Nichts gespeichert.")
            if not options["apply"]:
                self.stdout.write("Vorschau, nichts gespeichert.")
                return
            Measurement.objects.bulk_create(new)
            Measurement.objects.bulk_update(changed, FIELDS, batch_size=500)
        self.stdout.write("Import gespeichert.")
