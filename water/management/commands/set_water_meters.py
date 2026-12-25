"""Create meter records and assign existing readings by half-open date ranges."""
import base64
import binascii
import json
import sys
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from water.models import Reading, WaterMeter


METER_FIELDS = ("number", "manufacturer", "model", "installed_at", "removed_at",
                "initial_value", "final_value", "source", "note", "photo")


def _timestamp(value, label, nullable=False):
    if value is None and nullable:
        return None
    if not isinstance(value, str):
        raise CommandError(f"{label}: bitte einen ISO-Zeitpunkt mit Zeitzonenoffset angeben.")
    try:
        result = datetime.fromisoformat(value)
    except ValueError:
        raise CommandError(f"{label}: ungültiger ISO-Zeitpunkt.") from None
    if result.utcoffset() is None:
        raise CommandError(f"{label}: der Zeitstempel braucht einen Zeitzonenoffset.")
    return result


def _decimal(value, label, nullable=False):
    if value is None and nullable:
        return None
    try:
        result = Decimal(str(value))
        if not result.is_finite() or result < 0:
            raise InvalidOperation
    except (InvalidOperation, TypeError, ValueError):
        raise CommandError(f"{label}: bitte einen nichtnegativen Zahlenwert angeben.") from None
    return result


def _photo(value, label):
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise CommandError(f"{label}: photo_jpeg_base64 muss Base64-Text sein.")
    try:
        data = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raise CommandError(f"{label}: Foto ist kein gültiges Base64.") from None
    if not data.startswith(b"\xff\xd8\xff") or not data.endswith(b"\xff\xd9"):
        raise CommandError(f"{label}: Foto muss ein vollständiges JPEG sein.")
    return data


def parse_input(stream):
    try:
        payload = json.load(stream)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise CommandError("Die Standardeingabe enthält kein gültiges UTF-8-JSON.") from None
    if not isinstance(payload, dict) or not isinstance(payload.get("account"), str):
        raise CommandError("JSON braucht account als Benutzernamen und meters als Liste.")
    if not isinstance(payload.get("meters"), list) or not payload["meters"]:
        raise CommandError("meters muss mindestens einen Zähler enthalten.")

    meters = []
    numbers = set()
    for index, row in enumerate(payload["meters"], 1):
        label = f"Zähler {index}"
        if not isinstance(row, dict):
            raise CommandError(f"{label}: erwartet wird ein JSON-Objekt.")
        number = row.get("number")
        if not isinstance(number, str) or not number.strip():
            raise CommandError(f"{label}: number darf nicht leer sein.")
        number = number.strip()
        if number in numbers:
            raise CommandError(f"{label}: Zählernummer {number} kommt mehrfach vor.")
        numbers.add(number)
        try:
            meter = {
                "number": number,
                "manufacturer": row.get("manufacturer", ""),
                "model": row.get("model", ""),
                "installed_at": _timestamp(row.get("installed_at"), f"{label} installed_at", nullable=True),
                "removed_at": _timestamp(row.get("removed_at"), f"{label} removed_at", nullable=True),
                "initial_value": _decimal(row.get("initial_value"), f"{label} initial_value", nullable=True),
                "final_value": _decimal(row.get("final_value"), f"{label} final_value", nullable=True),
                "source": row.get("source", ""),
                "note": row.get("note", ""),
                "photo": _photo(row.get("photo_jpeg_base64"), label),
            }
        except (TypeError, AttributeError):
            raise CommandError(f"{label}: Textfelder müssen JSON-Zeichenketten sein.") from None
        for field in ("manufacturer", "model", "source", "note"):
            if not isinstance(meter[field], str):
                raise CommandError(f"{label}: {field} muss Text sein.")
        if meter["installed_at"] and meter["removed_at"] and meter["removed_at"] <= meter["installed_at"]:
            raise CommandError(f"{label}: removed_at muss nach installed_at liegen.")
        meters.append(meter)

    ordered = sorted(meters, key=lambda item: (
        item["installed_at"] is not None, item["installed_at"] or datetime.min.replace(tzinfo=UTC),
    ))
    if any(item["installed_at"] is None for item in ordered[1:]):
        raise CommandError("Nur der zeitlich erste Zähler darf installed_at=null haben.")
    for earlier, later in zip(ordered, ordered[1:]):
        if earlier["removed_at"] is None or earlier["removed_at"] > later["installed_at"]:
            raise CommandError(f"Die Zeiträume der Zähler {earlier['number']} und {later['number']} überschneiden sich.")
    return payload["account"], ordered


class Command(BaseCommand):
    help = "Erfasst Wasserzähler und ordnet vorhandene Ablesungen anhand ihrer Zeiträume zu."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Änderungen speichern; Standard ist Vorschau.")

    def handle(self, *args, **options):
        account_name, definitions = parse_input(sys.stdin)
        User = get_user_model()
        with transaction.atomic():
            owner = User.objects.select_for_update().filter(
                username=account_name, account__emergency=False,
            ).first()
            if owner is None:
                raise CommandError("Dieses persönliche Konto gibt es nicht.")
            existing = {
                meter.number: meter for meter in WaterMeter.objects.select_for_update().filter(owner=owner)
            }
            meters = {}
            new = []
            for definition in definitions:
                values = {field: definition[field] for field in METER_FIELDS}
                current = existing.get(definition["number"])
                if current is None:
                    current = WaterMeter(owner=owner, **values)
                    try:
                        current.full_clean()
                    except ValidationError as error:
                        raise CommandError(f"Zähler {definition['number']}: {error.messages[0]}") from None
                    new.append(current)
                elif any(getattr(current, field) != values[field] for field in METER_FIELDS):
                    raise CommandError(f"Zähler {definition['number']} existiert mit abweichenden Daten; nichts geändert.")
                meters[definition["number"]] = current

            planned_numbers = set(meters)
            for other in existing.values():
                if other.number in planned_numbers:
                    continue
                for definition in definitions:
                    starts_before_end = other.removed_at is None or definition["installed_at"] is None or definition["installed_at"] < other.removed_at
                    ends_after_start = definition["removed_at"] is None or other.installed_at is None or other.installed_at < definition["removed_at"]
                    if starts_before_end and ends_after_start:
                        raise CommandError(f"Der Zeitraum von Zähler {definition['number']} überschneidet sich mit vorhandenem Zähler {other.number}.")

            readings = list(Reading.objects.select_for_update().filter(owner=owner).order_by("measured_at"))
            assignments = []
            already_assigned = 0
            uncovered = 0
            for reading in readings:
                matching = next((item for item in definitions
                                 if (item["installed_at"] is None or item["installed_at"] <= reading.measured_at)
                                 and (item["removed_at"] is None or reading.measured_at < item["removed_at"])), None)
                if matching is None:
                    uncovered += 1
                    continue
                target = meters[matching["number"]]
                if reading.meter_id is not None and (
                    target.pk is None or reading.meter_id != target.pk
                ):
                    raise CommandError(f"Ablesung {reading.pk} ist bereits einem anderen Zähler zugeordnet; nichts geändert.")
                if reading.meter_id is None:
                    assignments.append((reading, target))
                else:
                    already_assigned += 1

            self.stdout.write(f"Zähler neu: {len(new)}, unverändert: {len(definitions) - len(new)}")
            self.stdout.write(f"Ablesungen zuzuordnen: {len(assignments)}, bereits zugeordnet: {already_assigned}, außerhalb der Zeiträume: {uncovered}")
            if not options["apply"]:
                self.stdout.write("Vorschau, nichts gespeichert.")
                return
            WaterMeter.objects.bulk_create(new)
            if new:
                persisted = {meter.number: meter for meter in WaterMeter.objects.filter(
                    owner=owner, number__in=[meter.number for meter in new],
                )}
                meters.update(persisted)
            for reading, target in assignments:
                reading.meter = target
            Reading.objects.bulk_update([reading for reading, _ in assignments], ["meter"], batch_size=500)
        self.stdout.write("Zähler erfasst und Ablesungen zugeordnet.")
