"""Gemeinsamer Import für Datei-Upload und Agent-Schnittstelle.

Format ``rainer-geldanlagen/1``: eine Liste flacher Einträge, als JSON-Objekt
``{"format": ..., "quelle": ..., "eintraege": [...]}`` oder als CSV mit
denselben Spaltennamen. Ein Eintrag ist entweder ein Stichtagswert
(``typ=wert``) oder eine Buchung (``typ=buchung``). Der Import ist
alles-oder-nichts: Bei einem fehlerhaften Eintrag wird nichts gespeichert.
"""
import csv
import io
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from . import access
from .models import Depot, Asset, ImportRun, Institution, Transaction, Valuation, validate_isin

FORMAT = "rainer-geldanlagen/1"
MAX_BYTES = 2_000_000
MAX_ROWS = 5000
COLUMNS = ("typ", "bank", "depot", "depot_art", "anlage", "isin", "anlageklasse", "datum",
           "wert", "stueck", "art", "betrag", "referenz", "quelle", "notiz")

TRANSACTION_KINDS = {
    "einzahlung": Transaction.Kind.DEPOSIT, "kauf": Transaction.Kind.DEPOSIT,
    "auszahlung": Transaction.Kind.WITHDRAWAL, "verkauf": Transaction.Kind.WITHDRAWAL,
    "ertrag": Transaction.Kind.INCOME, "dividende": Transaction.Kind.INCOME, "zinsen": Transaction.Kind.INCOME,
    "gebuehr": Transaction.Kind.FEE, "gebühr": Transaction.Kind.FEE,
}
ACCOUNT_KINDS = {value: value for value in Depot.Kind.values} | {
    "wertpapierdepot": Depot.Kind.DEPOT, "sparkonto": Depot.Kind.SAVINGS, "tagesgeld": Depot.Kind.SAVINGS,
    "sparvertrag": Depot.Kind.CONTRACT, "bausparvertrag": Depot.Kind.CONTRACT,
    "vermögensverwaltung": Depot.Kind.MANAGED, "versicherung": Depot.Kind.PENSION,
    "sonstiges": Depot.Kind.OTHER,
}
ASSET_CLASSES = {value: value for value in Asset.AssetClass.values} | {
    "aktie": Asset.AssetClass.STOCK, "investmentfonds": Asset.AssetClass.FUND, "fonds": Asset.AssetClass.FUND,
    "gemanagter fonds": Asset.AssetClass.MANAGED, "vermögensverwaltung": Asset.AssetClass.MANAGED,
    "anleihe": Asset.AssetClass.BOND, "sparvertrag": Asset.AssetClass.SAVINGS,
    "tagesgeld": Asset.AssetClass.CASH, "festgeld": Asset.AssetClass.CASH, "sonstiges": Asset.AssetClass.OTHER,
}


class ImportFormatError(ValueError):
    pass


@dataclass
class Report:
    dry_run: bool
    created_values: int = 0
    updated_values: int = 0
    unchanged_values: int = 0
    created_transactions: int = 0
    duplicate_transactions: int = 0
    conflicts: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    created_objects: list = field(default_factory=list)
    run_id: int | None = None

    @property
    def ok(self):
        return not self.errors

    @property
    def saved(self):
        return self.ok and not self.dry_run

    def as_dict(self):
        return {
            "ok": self.ok, "gespeichert": self.saved, "nur_pruefen": self.dry_run, "import_id": self.run_id,
            "werte_neu": self.created_values, "werte_geaendert": self.updated_values,
            "werte_unveraendert": self.unchanged_values, "buchungen_neu": self.created_transactions,
            "buchungen_doppelt": self.duplicate_transactions, "neu_angelegt": self.created_objects,
            "konflikte": self.conflicts, "fehler": self.errors,
        }


def parse_payload(raw, filename=""):
    """Liefert (Quelle, Einträge) aus JSON- oder CSV-Bytes."""
    if len(raw) > MAX_BYTES:
        raise ImportFormatError("Die Datei ist größer als 2 MB.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ImportFormatError("Die Datei muss UTF-8-kodiert sein.") from error
    stripped = text.lstrip()
    if filename.lower().endswith(".json") or stripped[:1] in "{[":
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, RecursionError) as error:
            raise ImportFormatError("Die JSON-Daten sind nicht lesbar.") from error
        return parse_json(data)
    return "", parse_csv(text)


def parse_json(data):
    source = ""
    if isinstance(data, dict):
        if data.get("format", FORMAT) != FORMAT:
            raise ImportFormatError(f"Unbekanntes Format, erwartet wird „{FORMAT}“.")
        source = data.get("quelle") or ""
        if not isinstance(source, str):
            raise ImportFormatError("„quelle“ muss Text sein.")
        data = data.get("eintraege")
    if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
        raise ImportFormatError("„eintraege“ muss eine Liste von Objekten sein.")
    if len(data) > MAX_ROWS:
        raise ImportFormatError(f"Höchstens {MAX_ROWS} Einträge je Import.")
    return source[:160], data


def parse_csv(text):
    sample = text[:4096]
    delimiter = ";" if sample.count(";") >= sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames or "typ" not in [name.strip().lower() for name in reader.fieldnames]:
        raise ImportFormatError("Die CSV-Datei braucht eine Kopfzeile mit der Spalte „typ“.")
    rows = []
    for row in reader:
        if len(rows) >= MAX_ROWS:
            raise ImportFormatError(f"Höchstens {MAX_ROWS} Einträge je Import.")
        rows.append({(key or "").strip().lower(): (value or "").strip() for key, value in row.items()})
    return rows


def _text(row, key, limit):
    value = row.get(key, "")
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        raise ValueError(f"„{key}“ muss Text sein.")
    value = value.strip()
    if len(value) > limit:
        raise ValueError(f"„{key}“ ist länger als {limit} Zeichen.")
    return value


def parse_decimal(value, key, places):
    if isinstance(value, bool) or value in (None, ""):
        raise ValueError(f"„{key}“ fehlt.")
    if isinstance(value, (int, float)):
        value = str(value)
    if not isinstance(value, str):
        raise ValueError(f"„{key}“ ist keine Zahl.")
    text = value.strip().replace("€", "").replace(" ", "").replace(" ", "")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    if not re.fullmatch(r"-?\d+(\.\d+)?", text):
        raise ValueError(f"„{key}“ ist keine Zahl.")
    try:
        number = Decimal(text)
    except InvalidOperation as error:
        raise ValueError(f"„{key}“ ist keine Zahl.") from error
    if number < 0:
        raise ValueError(f"„{key}“ darf nicht negativ sein.")
    if -number.as_tuple().exponent > places:
        raise ValueError(f"„{key}“ hat mehr als {places} Nachkommastellen.")
    if number >= Decimal(10) ** 12:
        raise ValueError(f"„{key}“ ist zu groß.")
    return number


def parse_date(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("„datum“ fehlt.")
    for pattern in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(value.strip(), pattern).date()
        except ValueError:
            continue
    raise ValueError("„datum“ muss JJJJ-MM-TT oder TT.MM.JJJJ sein.")


class _Resolver:
    def __init__(self, user, may_create, report):
        self.user, self.may_create, self.report = user, may_create, report

    def asset(self, row):
        bank, depot, name = _text(row, "bank", 120), _text(row, "depot", 120), _text(row, "anlage", 160)
        isin = _text(row, "isin", 12).upper()
        if isin:
            try:
                validate_isin(isin)
            except ValidationError as error:
                raise ValueError(error.messages[0]) from error
        candidates = access.assets(self.user)
        if bank:
            candidates = candidates.filter(account__institution__name__iexact=bank)
        if depot:
            candidates = candidates.filter(account__name__iexact=depot)
        if isin:
            found = list(candidates.filter(isin=isin)[:2])
            if len(found) == 1:
                return found[0]
            if len(found) > 1:
                raise ValueError("ISIN ist mehrdeutig, bitte „bank“ und „depot“ angeben.")
        if name and bank and depot:
            found = candidates.filter(name__iexact=name).first()
            if found:
                return found
        elif not isin:
            raise ValueError("Anlage nicht bestimmbar: „isin“ oder „bank“, „depot“ und „anlage“ angeben.")
        if not (self.may_create and name and bank and depot):
            raise ValueError("Anlage nicht gefunden." + ("" if self.may_create else
                             " Neue Anlagen dürfen mit diesem Zugang nicht angelegt werden."))
        return self._create(row, bank, depot, name, isin)

    def _create(self, row, bank, depot, name, isin):
        institution = access.institutions(self.user).filter(name__iexact=bank).first()
        if institution is None:
            institution = Institution.objects.create(owner=self.user, name=bank)
            self.report.created_objects.append(f"Bank {bank}")
        account = Depot.objects.filter(owner=self.user, institution=institution, name__iexact=depot).first()
        if account is None:
            kind = ACCOUNT_KINDS.get(_text(row, "depot_art", 40).lower(), Depot.Kind.DEPOT)
            account = Depot.objects.create(owner=self.user, institution=institution, name=depot, kind=kind)
            self.report.created_objects.append(f"Depot {bank} · {depot}")
        asset_class = ASSET_CLASSES.get(_text(row, "anlageklasse", 40).lower(), Asset.AssetClass.OTHER)
        asset = Asset.objects.create(owner=self.user, account=account, name=name, isin=isin, asset_class=asset_class)
        self.report.created_objects.append(f"Anlage {name}")
        return asset


def run_import(user, rows, *, channel, source="", token=None, may_create=True, overwrite=False, dry_run=False):
    report = Report(dry_run=dry_run)
    with transaction.atomic():
        run = ImportRun.objects.create(owner=user, channel=channel, token=token, source=source)
        resolver = _Resolver(user, may_create, report)
        for number, row in enumerate(rows, start=1):
            try:
                with transaction.atomic():
                    _apply(row, resolver, run, report, overwrite, number, source)
            except ValueError as error:
                report.errors.append({"eintrag": number, "meldung": str(error)})
            except IntegrityError:
                report.errors.append({"eintrag": number, "meldung":
                                      "Gleichzeitig geänderte Daten, bitte den Import wiederholen."})
            if len(report.errors) >= 50:
                break
        report.run_id = run.pk
        if report.saved:
            run.summary = {key: value for key, value in report.as_dict().items() if key != "fehler"}
            run.save(update_fields=["summary"])
        else:
            report.run_id = None
            transaction.set_rollback(True)
    return report


def _apply(row, resolver, run, report, overwrite, number, default_source):
    kind = _text(row, "typ", 20).lower()
    if kind not in {"wert", "buchung"}:
        raise ValueError("„typ“ muss „wert“ oder „buchung“ sein.")
    day = parse_date(row.get("datum"))
    if day > timezone.localdate():
        raise ValueError("„datum“ liegt in der Zukunft.")
    source = _text(row, "quelle", 160) or default_source
    asset = resolver.asset(row)
    if kind == "wert":
        value = parse_decimal(row.get("wert"), "wert", 2)
        quantity = row.get("stueck")
        quantity = parse_decimal(quantity, "stueck", 6) if quantity not in (None, "") else None
        existing = Valuation.objects.filter(asset=asset, date=day).first()
        if existing is None:
            Valuation.objects.create(asset=asset, date=day, value=value, quantity=quantity, source=source,
                                     import_run=run)
            report.created_values += 1
        elif existing.value == value and (quantity is None or existing.quantity == quantity):
            report.unchanged_values += 1
        elif overwrite:
            existing.value, existing.source, existing.quantity = value, source, quantity
            existing.save(update_fields=["value", "quantity", "source"])
            report.updated_values += 1
        else:
            report.conflicts.append({
                "eintrag": number, "anlage": asset.name, "datum": day.isoformat(),
                "vorhanden": str(existing.value), "neu": str(value),
            })
        return
    art = _text(row, "art", 20).lower()
    if art not in TRANSACTION_KINDS:
        raise ValueError("„art“ muss einzahlung, auszahlung, ertrag oder gebuehr sein.")
    amount = parse_decimal(row.get("betrag"), "betrag", 2)
    reference = _text(row, "referenz", 120)
    kind = TRANSACTION_KINDS[art]
    if reference:
        existing = Transaction.objects.filter(asset=asset, reference=reference).first()
        if existing and (existing.date, existing.kind, existing.amount) != (day, kind, amount):
            report.conflicts.append({
                "eintrag": number, "anlage": asset.name, "datum": day.isoformat(),
                "vorhanden": f"{existing.date.isoformat()} {existing.amount}", "neu": f"Referenz {reference}",
            })
            return
    else:
        # Gleiche Buchungen innerhalb derselben Datei sind echte Wiederholungen, keine Doppelimporte.
        existing = Transaction.objects.filter(asset=asset, date=day, kind=kind, amount=amount).exclude(
            import_run=run).first()
    if existing:
        report.duplicate_transactions += 1
        return
    Transaction.objects.create(asset=asset, date=day, kind=kind, amount=amount,
                               reference=reference, note=_text(row, "notiz", 200), source=source, import_run=run)
    report.created_transactions += 1


def undo(run):
    """Entfernt die vom Import neu angelegten Werte und Buchungen."""
    with transaction.atomic():
        removed = run.valuations.all().delete()[0] + run.transactions.all().delete()[0]
        run.delete()
    return removed
