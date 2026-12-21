import re
from collections import Counter
from datetime import date
from hashlib import sha256

from django.db import transaction

from .models import Vacation, VacationSource


MAX_SOURCE_BYTES = 512 * 1024
MAX_SOURCE_LINES = 5000

YEAR = r"[12][0-9]{3}"
ISO_DAY = rf"{YEAR}-[0-9]{{2}}-[0-9]{{2}}"
GERMAN_DAY = rf"[0-9]{{1,2}}\.[0-9]{{1,2}}\.{YEAR}"
EXACT_DAY = rf"(?:{ISO_DAY}|{GERMAN_DAY})(?![0-9])"
SEASON = r"(?:Sommer|Herbst|Winter|Frühling|Ostern|Pfingsten|Weihnachten)"
PARTIAL_DATE = re.compile(
    rf"^(?:(?P<season>{SEASON})\s+)?(?P<year>{YEAR})(?![0-9])"
    r"(?P<remainder>(?:[- /](?:~?[0-9]{1,2}|[?]+))+(?:[-/][?]+)?[?]*|[?]+)?",
    re.IGNORECASE,
)
DATE_HEADING = re.compile(rf"^(?:{EXACT_DAY}|(?:{SEASON}\s+)?{YEAR}(?![0-9]))", re.IGNORECASE)
TYPO_DATE = re.compile(r"^[0-9]{3}-[0-9]{2}-[0-9]{2}(?![0-9])")
EXACT_START = re.compile(rf"^(?P<start>{EXACT_DAY})(?P<uncertain>[?]+)?")
RANGE_END = re.compile(
    rf"^\s*(?:[-–—]\s*bis\b|bis\b|[-–—])\s*"
    rf"(?P<end>{EXACT_DAY}|[0-9]{{3}}-[0-9]{{2}}-[0-9]{{2}}|"
    r"-?[0-9]{2}-[0-9]{2}|-[0-9]{1,2}|[0-9]{1,2}\.[0-9]{1,2}\.)"
    r"(?P<uncertain>[?]+)?(?![0-9])",
    re.IGNORECASE,
)
SEPARATE_RANGE_END = re.compile(
    rf"^(?:bis\s*)?(?:{EXACT_DAY}|[0-9]{{3}}-[0-9]{{2}}-[0-9]{{2}}|"
    r"-?[0-9]{2}-[0-9]{2}|-[0-9]{1,2})(?:\?|$|\s|,)",
    re.IGNORECASE,
)


def _read_day(value, start=None):
    if "." in value:
        day, month, year = value.split(".")
        # A yearless dotted end date has no implicit year at a year boundary.
        return date(int(year) if year else start.year, int(month), int(day))
    if len(value) == 10:
        return date.fromisoformat(value)
    if start is not None:
        parts = value.lstrip("-").split("-")
        if len(parts) == 2:
            month, day = map(int, parts)
        else:
            month, day = start.month, int(parts[0])
        return date(start.year, month, day)
    raise ValueError("Unvollständiges Datum")


def _first_line(text):
    return text.split("\n", 1)[0].strip(" \t,–—-")


def _dates_and_destination(text):
    # Join only an explicit range connector to the next date line. The source keeps its original newlines.
    heading = re.sub(r"\s*\n\s*(bis\b)\s*\n\s*", r" \1 ", text, count=1, flags=re.IGNORECASE)
    heading = re.sub(r"(?<=bis)\s*\n\s*", " ", heading, count=1, flags=re.IGNORECASE)
    match = EXACT_START.match(heading)
    if match:
        return _exact_dates(heading, match)

    match = PARTIAL_DATE.match(heading)
    if match:
        return {
            "year": int(match["year"]),
            "period": match[0],
            "destination": _first_line(heading[match.end():].lstrip())[:250],
            "import_note": "Zeitraum in der Quelle nur ungefähr oder teilweise angegeben.",
        }
    return {
        "destination": _first_line(text)[:250],
        "import_note": "Ohne eindeutig zugeordnetes Datum. Reise oder Notiz prüfen.",
    }


def _exact_dates(heading, match):
    reported_start = match["start"]
    rest = heading[match.end():]
    range_end = RANGE_END.match(rest)
    period = " ".join(heading[:match.end() + (range_end.end() if range_end else 0)].split())
    year = int(reported_start[-4:] if "." in reported_start else reported_start[:4])
    start = end = None
    note = ""
    try:
        if match["uncertain"]:
            note = "Beginn in der Quelle ausdrücklich unsicher."
        else:
            start = _read_day(reported_start)
            if range_end:
                reported_end = _read_day(range_end["end"], start)
                if range_end["uncertain"]:
                    note = "Ende in der Quelle ausdrücklich unsicher."
                elif reported_end < start:
                    note = "Ende liegt laut Quelle vor dem Beginn. Zeitraum prüfen."
                else:
                    end = reported_end
            else:
                note = "Kein eindeutiges Enddatum in der Überschrift."
    except ValueError:
        note = "Ungültige Datumsangabe in der Quelle. Zeitraum prüfen."
    destination_text = rest[range_end.end():] if range_end else rest
    return {
        "year": year,
        "start_date": start,
        "end_date": end,
        "period": period,
        "destination": _first_line(destination_text.lstrip())[:250],
        "import_note": note,
    }


def _heading(line):
    return DATE_HEADING.match(line) or TYPO_DATE.match(line)


def _continues_range(previous, current):
    if not previous:
        return False
    if re.search(r"\bbis\s*$", previous, re.IGNORECASE):
        return bool(SEPARATE_RANGE_END.match(current))
    return bool(EXACT_START.fullmatch(previous) and re.match(r"^bis\b", current, re.IGNORECASE))


def parse_history(text):
    """Partition the original into contiguous source line ranges, including undated notes."""
    lines = text.splitlines()
    if len(lines) > MAX_SOURCE_LINES:
        raise ValueError(f"Die Quelle enthält mehr als {MAX_SOURCE_LINES} Zeilen.")
    starts = [0]
    previous = ""
    has_content = False
    for index, raw_line in enumerate(lines):
        line = raw_line.lstrip("\ufeff").strip()
        if line and has_content and (not previous or _heading(line)) and not _continues_range(previous, line):
            starts.append(index)
        if line:
            has_content = True
        previous = line

    entries = []
    seen = Counter()
    for first, last in zip(starts, [*starts[1:], len(lines)]):
        excerpt = "\n".join(lines[first:last]).lstrip("\ufeff").strip()
        if not excerpt:
            raise ValueError("Die Quelle enthält keinen Urlaubstext.")
        values = _dates_and_destination(excerpt)
        key = " ".join(excerpt.split()).casefold()
        seen[key] += 1
        entries.append((key, Vacation(first_line=first + 1, last_line=last, **values)))

    start_counts = Counter(entry.start_date for _, entry in entries if entry.start_date)
    for key, entry in entries:
        if seen[key] > 1:
            entry.import_note = f"{entry.import_note} Identischer Quellabschnitt vorhanden.".strip()
        elif entry.start_date and start_counts[entry.start_date] > 1:
            entry.import_note = f"{entry.import_note} Weiterer Vorschlag mit gleichem Beginn.".strip()
    return [entry for _, entry in entries]


def read_history(raw):
    if len(raw) > MAX_SOURCE_BYTES:
        raise ValueError("Die UTF-8-Quelle ist größer als 512 KiB.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Die Quelle muss als UTF-8 gespeichert sein.") from exc
    if "\x00" in text:
        raise ValueError("Die Quelle enthält Nullzeichen.")
    return text, sha256(raw).hexdigest(), parse_history(text)


@transaction.atomic
def store_history(owner, title, text, checksum, entries):
    source, created = VacationSource.objects.get_or_create(
        owner=owner, manual=False, checksum=checksum, defaults={"title": title, "text": text},
    )
    if created:
        for entry in entries:
            entry.source = source
        Vacation.objects.bulk_create(entries)
    return created
