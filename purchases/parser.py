import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from .netto import has_netto_header_v1

PARSER_VERSION = 2
MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_TEXT_BYTES = 4 * 1024 * 1024
PACK_UNITS = {"g", "kg", "ml", "l", "St"}
MONEY = r"-?(?:\d{1,3}(?:\.\d{3}){1,2}|\d{1,9}),\d{2}-?"
QUANTITY = r"\d{1,8}(?:,\d{1,3})?"
AMOUNT_LINE = re.compile(rf"^(?P<label>.+?)\s+(?P<amount>{MONEY})(?:\*?\s+(?P<tax>[A-Z]))?$")
TOTAL_LINE = re.compile(rf"^SUMME(?:\s*\[\d+\])?\s+(?P<amount>{MONEY})(?:\s+EUR)?$", re.I)
COUNT_LINE = re.compile(rf"^(?P<quantity>{QUANTITY})\s*x\s*(?P<price>{MONEY})$", re.I)
WEIGHT_LINE = re.compile(
    rf"^(?P<quantity>{QUANTITY})\s*(?P<unit>kg|l)\s*x\s*(?P<price>{MONEY})"
    r"\s*EUR/(?P<price_unit>kg|l)$",
    re.I,
)
PACK = re.compile(rf"(?P<size>{QUANTITY})\s*(?P<unit>kg|ml|gr?|l|st(?:k)?)\b", re.I)
DATE_LINE = re.compile(r"^(\d{2}\.\d{2}\.\d{2}(?:\d{2})?)\s+(\d{2}:\d{2})$")
ID_ROW = re.compile(r"^(\d{1,7})\s+(\d{3})\s+\d+\s*(\d{4})$")
DISCOUNT = re.compile(r"^(?:rabatt|coupon|gutschein|aktionsrabatt|sofortrabatt)\b", re.I)
DEPOSIT = re.compile(r"pfand|leergut", re.I)
CENT = Decimal(".01")


@dataclass
class ParsedLine:
    kind: str
    description: str
    amount: Decimal
    source_text: str
    source_start: int
    source_end: int
    quantity: Decimal | None = None
    quantity_unit: str = ""
    unit_price: Decimal | None = None
    pack_size: Decimal | None = None
    pack_unit: str = ""
    discounted: bool = False
    discount_amount: Decimal = Decimal("0")


@dataclass
class ParsedReceipt:
    purchase_date: date | None = None
    total: Decimal | None = None
    receipt_number: str = ""
    is_netto: bool = False
    original_text: str = ""
    lines: list[ParsedLine] = field(default_factory=list)
    review_reasons: list[str] = field(default_factory=list)


class PdfExtractionError(Exception):
    pass


def extract_pdf_text(data):
    executables = [shutil.which(name) for name in ("prlimit", "bwrap", "pdftotext")]
    if not all(executables):
        raise PdfExtractionError("Die Werkzeuge für die isolierte PDF-Auswertung fehlen.")
    prlimit, bwrap, pdftotext = executables
    if not pdftotext.startswith("/usr/"):
        raise PdfExtractionError("Der PDF-Parser muss unter /usr installiert sein.")
    command = [
        prlimit, "--as=268435456", f"--fsize={MAX_TEXT_BYTES}",
        "--cpu=8", "--nofile=64", "--core=0", "--", bwrap,
        "--unshare-all", "--die-with-parent", "--new-session",
        "--ro-bind", "/usr", "/usr",
        "--symlink", "usr/bin", "/bin",
        "--symlink", "usr/lib", "/lib",
        "--symlink", "usr/lib64", "/lib64",
        "--tmpfs", "/tmp", "--chdir", "/tmp",
        "--clearenv", "--setenv", "LC_ALL", "C.UTF-8",
        "--", pdftotext, "-layout", "-enc", "UTF-8", "-", "-",
    ]
    with tempfile.TemporaryFile() as output:
        try:
            subprocess.run(
                command,
                input=data,
                stdout=output,
                stderr=subprocess.DEVNULL,
                timeout=12,
                env={"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"},
                check=True,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise PdfExtractionError("Die isolierte PDF-Auswertung ist fehlgeschlagen.") from exc
        output.seek(0)
        raw = output.read(MAX_TEXT_BYTES + 1)
    if not raw or len(raw) >= MAX_TEXT_BYTES:
        raise PdfExtractionError("Das PDF enthält keinen lesbaren Bontext innerhalb des Größenlimits.")
    try:
        return raw.decode("utf-8").replace("\x00", "\ufffd")
    except UnicodeDecodeError as exc:
        raise PdfExtractionError("Die PDF-Auswertung lieferte keinen gültigen UTF-8-Text.") from exc


def decimal_german(value):
    negative = value.startswith("-") or value.endswith("-")
    result = Decimal(value.strip("-").replace(".", "").replace(",", "."))
    return -result if negative else result


def _quantity_fits(quantity, price, amount):
    return (quantity * price).quantize(CENT, rounding=ROUND_HALF_UP) == abs(amount)


def _pack(description):
    matches = list(PACK.finditer(description))
    if len(matches) != 1:
        return None, ""
    match = matches[0]
    leftover = description[:match.start()].rstrip()
    if re.search(r"\d+\s*[x×]\s*$", leftover, re.I):
        return None, ""
    unit = {"gr": "g", "stk": "St", "st": "St"}.get(match["unit"].lower(), match["unit"].lower())
    size = decimal_german(match["size"])
    return (size, unit) if size > 0 else (None, "")


def _date_and_identity(lines, result):
    for index, (_, line, _) in enumerate(lines[:-1]):
        if re.fullmatch(r"Datum\s+Uhrzeit", line, re.I):
            date_match = DATE_LINE.fullmatch(lines[index + 1][1])
            if date_match:
                date_text = date_match[1]
                date_format = "%d.%m.%Y" if len(date_text) == 10 else "%d.%m.%y"
                try:
                    result.purchase_date = datetime.strptime(date_text, date_format).date()
                except ValueError:
                    result.review_reasons.append("Ungültiges Einkaufsdatum.")
        if re.fullmatch(r"Filiale\s+Pos\s+Bed\s+Bon-Nr\.?", line, re.I):
            match = ID_ROW.fullmatch(lines[index + 1][1])
            if match:
                result.receipt_number = f"{int(match[1])}/{match[2]}/{match[3]}"


def _set_weight(line, weight, raw, index, reasons):
    quantity, unit, price, price_unit = weight.groups()
    quantity = decimal_german(quantity)
    price = decimal_german(price)
    if (
        quantity <= 0 or price < 0 or unit.casefold() != price_unit.casefold()
        or not _quantity_fits(quantity, price, line.amount)
    ):
        reasons.append(f"Menge und Preis ergeben den Betrag in Zeile {index} nicht.")
    line.quantity = quantity
    line.quantity_unit = unit.casefold()
    line.unit_price = price
    line.pack_size, line.pack_unit = None, ""
    line.source_text += "\n" + raw
    line.source_end = index


def _line_kind(label, amount):
    if DISCOUNT.match(label):
        return "discount"
    if DEPOSIT.search(label):
        return "deposit"
    if amount < 0:
        return "return"
    return "product"


def _parse_items(lines, result):
    pending_count = None
    previous_item = None
    for index, normalized, raw in lines:
        count = COUNT_LINE.fullmatch(normalized)
        weight = WEIGHT_LINE.fullmatch(normalized)
        amount = AMOUNT_LINE.fullmatch(normalized)
        if count and pending_count is None:
            pending_count = (count, index, raw)
            previous_item = None
        elif weight and previous_item is not None and pending_count is None:
            _set_weight(previous_item, weight, raw, index, result.review_reasons)
            previous_item = None
        elif amount and len(amount["label"]) <= 255:
            label = amount["label"]
            value = decimal_german(amount["amount"])
            kind = _line_kind(label, value)
            item = ParsedLine(kind, label, value, raw, index, index)
            if kind in {"product", "return", "deposit"}:
                item.quantity, item.quantity_unit, item.unit_price = Decimal("1"), "St", abs(value)
                item.pack_size, item.pack_unit = _pack(label) if kind == "product" else (None, "")
                if pending_count:
                    count, start, count_raw = pending_count
                    item.quantity = decimal_german(count["quantity"])
                    item.unit_price = decimal_german(count["price"])
                    item.source_text = count_raw + "\n" + raw
                    item.source_start = start
                    if (
                        item.quantity <= 0 or item.quantity != item.quantity.to_integral_value()
                        or item.unit_price < 0 or not _quantity_fits(item.quantity, item.unit_price, value)
                    ):
                        result.review_reasons.append(f"Menge und Preis ergeben den Betrag in Zeile {index} nicht.")
            elif pending_count:
                result.review_reasons.append(f"Unzugeordnete Mengenangabe vor Zeile {index}.")
            pending_count = None
            previous_item = item if kind in {"product", "return"} else None
            result.lines.append(item)
        else:
            result.review_reasons.append(f"Unbekanntes Positionsformat in Zeile {index}.")
            pending_count = None
            previous_item = None
    if pending_count:
        result.review_reasons.append("Die letzte Mengenangabe besitzt keine Position.")


def parse_netto(text):
    result = ParsedReceipt(original_text=text, is_netto=has_netto_header_v1(text))
    lines = [
        (index, line.strip(), line)
        for index, line in enumerate(text.splitlines(), start=1)
        if line.strip()
    ]
    header = next((index for index, (_, line, _) in enumerate(lines) if line == "EUR"), None)
    totals = [
        (index, TOTAL_LINE.fullmatch(line))
        for index, (_, line, _) in enumerate(lines)
        if TOTAL_LINE.fullmatch(line)
    ]
    _date_and_identity(lines, result)
    if result.purchase_date is None:
        result.review_reasons.append("Einkaufsdatum fehlt.")
    if not result.is_netto:
        result.review_reasons.append("Händler im Belegkopf nicht eindeutig erkannt.")
    if (
        header is None
        or not result.is_netto
        or len(totals) != 1 or totals[0][0] <= header
    ):
        result.review_reasons.append("Netto-Positionsbereich oder Bonendbetrag nicht eindeutig.")
        return result
    total_index, total = totals[0]
    result.total = decimal_german(total["amount"])
    _parse_items(lines[header + 1:total_index], result)
    if not result.lines or sum((line.amount for line in result.lines), Decimal("0")) != result.total:
        result.review_reasons.append("Die Positionen ergeben den Bonendbetrag nicht centgenau.")
    _assign_explicit_discounts(result.lines)
    return result


def _assign_explicit_discounts(lines):
    for discount in lines:
        if discount.kind != "discount" or discount.amount >= 0:
            continue
        prefix, separator, label = discount.description.partition(":")
        if not separator or not DISCOUNT.fullmatch(prefix.strip()):
            continue
        candidates = [
            line for line in lines
            if line.kind == "product" and line.description.casefold() == label.strip().casefold()
        ]
        if len(candidates) == 1 and candidates[0].amount + candidates[0].discount_amount + discount.amount >= 0:
            candidates[0].discounted = True
            candidates[0].discount_amount += discount.amount
