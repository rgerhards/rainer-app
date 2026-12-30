import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import ROUND_HALF_UP, Decimal

from .netto import has_netto_header_v1

PARSER_VERSION = 10
MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_TEXT_BYTES = 4 * 1024 * 1024
PACK_UNITS = {"g", "kg", "ml", "l", "St"}
MONEY = r"-?(?:\d{1,3}(?:\.\d{3}){1,2}|\d{1,9}),\d{2}-?"
QUANTITY = r"\d{1,8}(?:,\d{1,3})?"
AMOUNT_LINE = re.compile(rf"^(?P<label>.+?)\s+(?P<amount>{MONEY})(?:\*?\s+(?P<tax>[A-Z]))?$")
TOTAL_LINE = re.compile(rf"^SUMME(?:\s*\[\d+\])?\s+(?P<amount>{MONEY})(?:\s+EUR)?$", re.I)
EDEKA_TAX = r"(?:\s+[A-Z]|\*\s*[A-Z])?"
EDEKA_AMOUNT = re.compile(rf"^(?P<label>.+?)\s+(?P<amount>{MONEY}){EDEKA_TAX}$")
EDEKA_COUNT = re.compile(
    rf"^(?P<label>.+?)\s+(?P<price>{MONEY})\s+€\s+x\s+(?P<quantity>{QUANTITY})"
    rf"\s+(?P<amount>{MONEY}){EDEKA_TAX}$",
    re.I,
)
EURO_SIGN_TOTAL = re.compile(rf"^SUMME\s+€\s+(?P<amount>{MONEY})$", re.I)
EDEKA_POSTEN = re.compile(r"Posten:\s*[0-9]+", re.I)
INLINE_DATE = re.compile(
    r"Datum\s+(\d{2}\.\d{2}\.\d{2}(?:\d{2})?)\s+(\d{2}:\d{2})\s+Uhr", re.I,
)
EDEKA_MARKET = re.compile(r"E[- ]Center\s+\S.*", re.I)
REWE_TOTAL = re.compile(rf"SUMME\s+EUR\s+(?P<amount>{MONEY})", re.I)
REWE_COUNT = re.compile(rf"(?P<quantity>{QUANTITY})\s+Stk\s+x\s+(?P<price>{MONEY})", re.I)
REWE_COUNT_PREFIX = re.compile(r"\S+\s+Stk\s+x\b", re.I)
REWE_DATE = re.compile(
    r"(?P<date>[0-9]{2}\.[0-9]{2}\.[0-9]{4})\s+[0-9]{2}:[0-9]{2}\s+Bon-Nr\.:\s*(?P<bon>[0-9]{1,16})",
    re.I,
)
REWE_MARKET = re.compile(
    r"Markt:\s*(?P<market>[0-9]{1,7})\s+Kasse:\s*(?P<register>[0-9]{1,7})\s+Bed\.:\s*[0-9]+",
    re.I,
)
ALDI_HEADER = re.compile(r"ALDI\s+S(?:Ü|UE)D", re.I)
ALDI_AMOUNT = re.compile(rf"^(?:[0-9]{{6,8}}\s+)?(?P<label>.+?)\s+(?P<amount>{MONEY})\s+[A-Z]$")
ALDI_TOTAL = re.compile(rf"S\s*u\s*m\s*m\s*e\s+(?P<amount>{MONEY})", re.I)
ALDI_CARD_HEADER = re.compile(r"K-U-N-D-E-N-B-E-L-E-G", re.I)
ALDI_FOOTER = re.compile(
    r"\*(?P<bon>[0-9]{1,16})\s+(?P<register>[A-Z]{2}[0-9]{1,7}/[0-9]{1,7}/[0-9]{1,7})"
    r"\s+(?P<date>[0-9]{2}\.[0-9]{2}\.[0-9]{2}(?:[0-9]{2})?)\s+[0-9]{2}:[0-9]{2}",
    re.I,
)
COLOSSEO_ADDRESS = re.compile(r"(?:D-)?[0-9]{5}\s+\S.*", re.I)
COLOSSEO_DATE = re.compile(
    r"Tisch:\s*.+?\s+Datum\s*:?\s*(?P<date>[0-9]{2}/[0-9]{2}/[0-9]{4})\s+[0-9]{2}:[0-9]{2}",
    re.I,
)
COLOSSEO_NUMBER = re.compile(r"Rechnung\s+Nr\.?\s*(?P<number>[0-9]{1,16})", re.I)
COLOSSEO_TAX_ID = re.compile(r"St\.\s*Nr\.?\s*:?\s*\S+(?:\s+Manager)?", re.I)
COLOSSEO_DIVIDER = re.compile(r"[-.=_]{3,}")
COLOSSEO_MONEY = r"[0-9]{1,9}[.,][0-9]{2}"
COLOSSEO_ITEM = re.compile(
    rf"(?P<quantity>[0-9]{{1,8}})\s+(?P<label>\S.*?)\s+(?P<price>{COLOSSEO_MONEY})\s+(?P<amount>{COLOSSEO_MONEY})",
)
COLOSSEO_TAX = re.compile(
    rf"Netto\s+[0-9]{{1,2}}(?:[.,][0-9]{{1,2}})?\s*%\s+(?P<net>{COLOSSEO_MONEY})"
    rf"\s+enth\.\s*MwSt\s*:\s*(?P<tax>{COLOSSEO_MONEY})",
    re.I,
)
COLOSSEO_TOTAL = re.compile(rf"Summe\s+Eur\s+(?P<amount>{COLOSSEO_MONEY})", re.I)
MPREIS_COMPANY = re.compile(r"MPREIS\s+Warenvertriebs\s+GmbH", re.I)
MPREIS_CONTACT = re.compile(r"\s+(?:Tel(?:\.|:|\s)|UID\b)", re.I)
MPREIS_BRANCH = re.compile(r"Filiale\s+MPREIS\s+(?P<store>[0-9]{1,7})", re.I)
MPREIS_ADDRESS = re.compile(r"[0-9]{4}\s+[^,]+,\s*\S.*")
MPREIS_HEADER = re.compile(r"Verkaufsbon\s+Menge\s+EH\s+Preis\s+Wert\s+S", re.I)
MPREIS_TOTAL = re.compile(rf"ENDSUMME\s+(?P<amount>{MONEY})\s*€", re.I)
MPREIS_TAX_CODE = r"(?:\s+|\s*\*\s*)(?P<tax>[A-Z])"
MPREIS_ITEM = re.compile(rf"(?P<label>\S.*?)\s+(?P<amount>{MONEY}){MPREIS_TAX_CODE}")
MPREIS_COUNT = re.compile(
    rf"(?P<label>\S.*?)\s+(?P<quantity>{QUANTITY})\s+(?P<unit>ST|TY|KG|L)"
    rf"\s+(?P<price>{MONEY})\s+(?P<amount>{MONEY}){MPREIS_TAX_CODE}",
    re.I,
)
MPREIS_INCOMPLETE_COUNT = re.compile(r"\s\S+\s+(?:ST|TY)(?:\s+\S+)?$|\s\S+\s+(?:KG|L)\s+\S+$", re.I)
MPREIS_PRICE_SUFFIX = re.compile(rf"(?:^|\s){MONEY}$")
MPREIS_PAYMENT = re.compile(rf"KARTENZAHLUNG\s+EUR\s+(?P<amount>{MONEY})", re.I)
MPREIS_TAX_HEADER = re.compile(r"Steuern\s+NETTO\s+MWST\s+BRUTTO", re.I)
MPREIS_TAX_ROW = re.compile(
    rf"(?P<code>[A-Z])\s+[0-9]{{1,3}}(?:,[0-9]{{1,2}})?\s*%"
    rf"\s+(?P<net>{MONEY})\s+(?P<tax>{MONEY})\s+(?P<gross>{MONEY})",
)
MPREIS_FOOTER_HEADER = re.compile(r"FIL/KAS/BON\s+DATUM\s+ZEIT\s+BED/GL", re.I)
MPREIS_FOOTER = re.compile(
    r"(?P<store>[0-9]{1,7})/(?P<register>[0-9]{1,7})/(?P<bon>[0-9]{1,16})"
    r"\s+(?P<date>[0-9]{2}\.[0-9]{2}\.[0-9]{2}(?:[0-9]{2})?)"
    r"\s+(?:[01][0-9]|2[0-3]):[0-5][0-9]\s+[0-9]+/[0-9]+",
)
SPORT_WOELL_HEADER = re.compile(r"Sport\s+Wöll", re.I)
SPORT_WOELL_STREET = re.compile(r"Tristenaustraße\s+3", re.I)
SPORT_WOELL_CITY = re.compile(r"A-6213\s+Pertisau", re.I)
SPORT_WOELL_DATE = re.compile(r"[0-9]{2}/[0-9]{2}/[0-9]{4}")
SPORT_WOELL_NUMBER = re.compile(r"Bon\s+(?P<number>[0-9]{1,16})", re.I)
SPORT_WOELL_TIME = re.compile(r"Zeit:\s*(?:[01][0-9]|2[0-3]):[0-5][0-9]", re.I)
SPORT_WOELL_ITEM = re.compile(rf"1\s*[x×]\s+(?P<label>\S.*?)\s+(?P<amount>{MONEY})", re.I)
SPORT_WOELL_TOTAL = re.compile(rf"Summe\s+(?P<amount>{MONEY})", re.I)
POSTAL_ADDRESS = re.compile(r"[0-9]{5}\s+\S.*")
STREET_ADDRESS = re.compile(r".+\s+[0-9]+[a-z]?", re.I)
COUNT_LINE = re.compile(rf"^(?P<quantity>{QUANTITY})\s*x\s*(?P<price>{MONEY})$", re.I)
WEIGHT_LINE = re.compile(
    rf"^(?P<quantity>{QUANTITY})\s*(?P<unit>kg|l)\s*x\s*(?P<price>{MONEY})"
    r"\s*EUR/(?P<price_unit>kg|l)$",
    re.I,
)
PACK = re.compile(rf"(?P<size>{QUANTITY})\s*(?P<unit>kg|ml|gr?|l|st(?:k)?)\b", re.I)
MULTIPACK = re.compile(
    rf"(?<!\S)(?:(?P<count_before>[0-9]{{1,3}})\s*x\s*)?"
    rf"(?P<size>{QUANTITY})\s*(?P<unit>kg|ml|g|l)(?:\s*x\s*(?P<count_after>[0-9]{{1,3}}))?(?!\S)",
    re.I,
)
DATE_LINE = re.compile(r"^(\d{2}\.\d{2}\.\d{2}(?:\d{2})?)\s+(\d{2}:\d{2})$")
ID_ROW = re.compile(r"^(\d{1,7})\s+(\d{3})\s+\d+\s*(\d{4})$")
NETTO_PAPER_ID = re.compile(
    r"(?P<store>[0-9]{1,7})\s+(?P<register>[0-9]{3})\s+[0-9]{1,8}\s+(?P<bon>[0-9]{5,16})"
    r"\s+[0-9]{2}:[0-9]{2}\s+(?P<date>[0-9]{2}\.[0-9]{2}\.[0-9]{2}(?:[0-9]{2})?)",
)
DISCOUNT = re.compile(r"^(?:rabatt|coupon|gutschein|aktionsrabatt|sofortrabatt|mopro_rabatt)\b", re.I)
NETTO_FREE_DISCOUNT = "gratis"
DEPOSIT = re.compile(r"pfand|leergut", re.I)
NETTO_FULL_CRATE = "traeg.voll 12x0,7/0,75l"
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
    receipt_time: time | None = None
    purchase_date: date | None = None
    total: Decimal | None = None
    receipt_number: str = ""
    merchant: str = ""
    branch: str = ""
    original_text: str = ""
    lines: list[ParsedLine] = field(default_factory=list)
    review_reasons: list[str] = field(default_factory=list)

    @property
    def is_netto(self):
        return self.merchant == "netto"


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


def _multipack(description):
    matches = list(MULTIPACK.finditer(description))
    if len(matches) != 1:
        return _pack(description) if not matches else (None, "")
    match = matches[0]
    before, after = match["count_before"], match["count_after"]
    if before and after:
        return None, ""
    size = decimal_german(match["size"]) * int(before or after or 1)
    return (size, match["unit"].lower()) if 0 < size < 1_000_000_000 else (None, "")


def _set_purchase_date(result, value):
    date_format = "%d.%m.%Y" if len(value) == 10 else "%d.%m.%y"
    try:
        purchase_date = datetime.strptime(value, date_format).date()
    except ValueError:
        result.review_reasons.append("Ungültiges Einkaufsdatum.")
    else:
        if result.purchase_date is None:
            result.purchase_date = purchase_date
        elif result.purchase_date != purchase_date:
            result.review_reasons.append("Der Beleg enthält unterschiedliche Einkaufsdaten.")


def _netto_date_and_identity(lines, result):
    for index, (_, line, _) in enumerate(lines[:-1]):
        if re.fullmatch(r"Datum\s+Uhrzeit", line, re.I):
            date_match = DATE_LINE.fullmatch(lines[index + 1][1])
            if date_match:
                _set_purchase_date(result, date_match[1])
        if re.fullmatch(r"Filiale\s+Pos\s+Bed\s+Bon-Nr\.?", line, re.I):
            match = ID_ROW.fullmatch(lines[index + 1][1])
            if match:
                result.receipt_number = f"{int(match[1])}/{match[2]}/{match[3]}"
                if result.is_netto:
                    result.branch = f"Filiale {int(match[1])}"


def _netto_paper_footer(footer, result):
    identities = {
        (match["store"], match["register"], match["bon"], match["date"])
        for _, line, _ in footer
        if (match := NETTO_PAPER_ID.fullmatch(line)) is not None
    }
    if len(identities) > 1:
        result.review_reasons.append("Die Netto-Bonkennung im Belegfuß ist mehrdeutig.")
    elif identities:
        store, register, bon, purchase_date = identities.pop()
        receipt_number = f"{int(store)}/{register}/{bon}"
        if result.receipt_number and receipt_number != result.receipt_number:
            result.review_reasons.append("Der Beleg enthält unterschiedliche Netto-Bonkennungen.")
        else:
            result.receipt_number = receipt_number
            result.branch = f"Filiale {int(store)}"
        _set_purchase_date(result, purchase_date)
        for _, line, _ in footer:
            if date_match := INLINE_DATE.fullmatch(line):
                _set_purchase_date(result, date_match[1])

    printed_totals = [
        decimal_german(match["amount"]) for _, line, _ in footer
        if (match := EURO_SIGN_TOTAL.fullmatch(line)) is not None
    ]
    if printed_totals and (len(printed_totals) != 1 or printed_totals[0] != result.total):
        result.review_reasons.append("Die Netto-Summen auf dem Beleg stimmen nicht eindeutig überein.")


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


def _line_kind(label, amount, merchant):
    if DISCOUNT.match(label) or is_netto_free_discount(merchant, label, amount):
        return "discount"
    if DEPOSIT.search(label) or (merchant == "netto" and label.casefold() == NETTO_FULL_CRATE):
        return "deposit"
    if amount < 0:
        return "return"
    return "product"


def _set_count(item, count, index, reasons):
    item.quantity = decimal_german(count["quantity"])
    item.unit_price = decimal_german(count["price"])
    if (
        item.quantity <= 0 or item.quantity != item.quantity.to_integral_value()
        or item.unit_price < 0 or not _quantity_fits(item.quantity, item.unit_price, item.amount)
    ):
        reasons.append(f"Menge und Preis ergeben den Betrag in Zeile {index} nicht.")


def _parse_items(lines, result, *, edeka=False, rewe=False):
    pending_count = None
    previous_item = None
    amount_pattern = {"edeka": EDEKA_AMOUNT, "aldi_sued": ALDI_AMOUNT}.get(result.merchant, AMOUNT_LINE)
    pack = _multipack if result.merchant == "aldi_sued" else _pack
    for index, normalized, raw in lines:
        count = COUNT_LINE.fullmatch(normalized)
        weight = WEIGHT_LINE.fullmatch(normalized)
        inline_count = EDEKA_COUNT.fullmatch(normalized) if edeka else None
        trailing_count = REWE_COUNT.fullmatch(normalized) if rewe else None
        amount = inline_count or amount_pattern.fullmatch(normalized)
        if rewe and re.fullmatch(r"-{3,}", normalized):
            previous_item = None
        elif trailing_count and previous_item is not None and pending_count is None:
            _set_count(previous_item, trailing_count, index, result.review_reasons)
            previous_item.source_text += "\n" + raw
            previous_item.source_end = index
            previous_item = None
        elif rewe and REWE_COUNT_PREFIX.match(normalized):
            result.review_reasons.append(f"Unzugeordnete oder ungültige Mengenangabe in Zeile {index}.")
            pending_count = None
            previous_item = None
        elif count and pending_count is None:
            pending_count = (count, index, raw)
            previous_item = None
        elif weight and previous_item is not None and pending_count is None:
            _set_weight(previous_item, weight, raw, index, result.review_reasons)
            previous_item = None
        elif amount and len(amount["label"]) <= 255 and (not edeka or "€" not in amount["label"]):
            label = amount["label"]
            value = decimal_german(amount["amount"])
            kind = _line_kind(label, value, result.merchant)
            item = ParsedLine(kind, label, value, raw, index, index)
            if kind in {"product", "return", "deposit"}:
                item.quantity, item.quantity_unit, item.unit_price = Decimal("1"), "St", abs(value)
                if kind == "product":
                    item.pack_size, item.pack_unit = pack(label)
                if inline_count is not None and pending_count is None:
                    _set_count(item, inline_count, index, result.review_reasons)
                elif pending_count and inline_count is None:
                    count, start, count_raw = pending_count
                    _set_count(item, count, index, result.review_reasons)
                    item.source_text = count_raw + "\n" + raw
                    item.source_start = start
                elif pending_count:
                    result.review_reasons.append(f"Widersprüchliche Mengenangaben vor Zeile {index}.")
            elif pending_count or inline_count is not None:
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


def _lines(text):
    return [
        (index, line.strip(), line)
        for index, line in enumerate(text.splitlines(), start=1)
        if line.strip()
    ]


def parse_netto(text):
    result = ParsedReceipt(original_text=text, merchant="netto" if has_netto_header_v1(text) else "")
    lines = _lines(text)
    header = next((index for index, (_, line, _) in enumerate(lines) if line == "EUR"), None)
    totals = [
        (index, TOTAL_LINE.fullmatch(line))
        for index, (_, line, _) in enumerate(lines)
        if TOTAL_LINE.fullmatch(line)
    ]
    _netto_date_and_identity(lines, result)
    if not result.is_netto:
        result.review_reasons.append("Händler im Belegkopf nicht eindeutig erkannt.")
    if (
        header is None
        or not result.is_netto
        or len(totals) != 1 or totals[0][0] <= header
    ):
        if result.purchase_date is None:
            result.review_reasons.append("Einkaufsdatum fehlt.")
        result.review_reasons.append("Netto-Positionsbereich oder Bonendbetrag nicht eindeutig.")
        return result
    total_index, total = totals[0]
    result.total = decimal_german(total["amount"])
    _netto_paper_footer(lines[total_index + 1:], result)
    if result.purchase_date is None:
        result.review_reasons.append("Einkaufsdatum fehlt.")
    _parse_items(lines[header + 1:total_index], result)
    _reconcile(result)
    return result


def _edeka_header(lines, header):
    if header is None:
        return None
    labels = [" ".join(label.split()) for _, label, _ in lines[:header]]
    if labels and labels[0].casefold() == "edeka":
        labels = labels[1:]
    if len(labels) >= 3 and EDEKA_MARKET.fullmatch(labels[0]):
        market, street, city = labels[:3]
        branch = f"{market}, {street}, {city}"
        if STREET_ADDRESS.fullmatch(street) and POSTAL_ADDRESS.fullmatch(city) and len(branch) <= 255:
            return branch
    return None


def parse_edeka(text):
    result = ParsedReceipt(original_text=text)
    lines = _lines(text)
    headers = [index for index, (_, label, _) in enumerate(lines) if label == "EUR"]
    header = headers[0] if len(headers) == 1 else None
    branch = _edeka_header(lines, header)
    if branch is None:
        result.review_reasons.append("Händler und Filiale im Belegkopf nicht eindeutig erkannt.")
        return result
    result.merchant = "edeka"
    result.branch = branch
    totals = [
        (index, match)
        for index, (_, label, _) in enumerate(lines)
        if (match := EURO_SIGN_TOTAL.fullmatch(label)) is not None
    ]
    if len(totals) != 1 or totals[0][0] <= header + 1:
        result.review_reasons.append("EDEKA-Positionsbereich oder Bonendbetrag nicht eindeutig.")
        return result
    total_index, total = totals[0]
    dates = {
        match[1] for _, label, _ in lines[total_index + 1:]
        if (match := INLINE_DATE.fullmatch(label)) is not None
    }
    if len(dates) == 1:
        _set_purchase_date(result, dates.pop())
    if result.purchase_date is None:
        result.review_reasons.append("Einkaufsdatum fehlt oder ist nicht eindeutig.")
    result.total = decimal_german(total["amount"])
    positions = lines[header + 1:total_index]
    if EDEKA_POSTEN.fullmatch(positions[-1][1]):
        positions.pop()
    _parse_items(positions, result, edeka=True)
    _reconcile(result)
    return result


def edeka_footer_time(text, purchase_date):
    """Recover the printed time from the footer of an existing EDEKA transcription."""
    lines = _lines(text)
    totals = [index for index, (_, label, _) in enumerate(lines) if EURO_SIGN_TOTAL.fullmatch(label)]
    if len(totals) != 1:
        return None
    timestamps = set()
    for _, label, _ in lines[totals[0] + 1:]:
        if match := INLINE_DATE.fullmatch(label):
            date_text, time_text = match.groups()
            date_format = "%d.%m.%Y" if len(date_text) == 10 else "%d.%m.%y"
            try:
                timestamp = datetime.strptime(date_text, date_format).date(), time.fromisoformat(time_text)
            except ValueError:
                return None
            timestamps.add(timestamp)
    if len(timestamps) == 1:
        printed_date, printed_time = timestamps.pop()
        if printed_date == purchase_date:
            return printed_time
    return None


def _rewe_footer(footer, result):
    identities = {
        (match["date"], match["bon"])
        for _, line, _ in footer
        if (match := REWE_DATE.fullmatch(line)) is not None
    }
    branches = {
        (match["market"], match["register"])
        for _, line, _ in footer
        if (match := REWE_MARKET.fullmatch(line)) is not None
    }
    bon = ""
    if len(identities) == 1:
        purchase_date, bon = identities.pop()
        _set_purchase_date(result, purchase_date)
    else:
        result.review_reasons.append("REWE-Einkaufsdatum oder Bonnummer nicht eindeutig erkannt.")
    if len(branches) != 1:
        result.review_reasons.append("REWE-Marktnummer oder Kasse nicht eindeutig erkannt.")
        return
    market, register = branches.pop()
    branch = f"Markt {market}, {result.branch}" if result.branch else f"Markt {market}"
    if len(branch) <= 255:
        result.branch = branch
    if bon and result.purchase_date is not None:
        result.receipt_number = f"{int(market)}/{int(register)}/{bon}"


def parse_rewe(text):
    result = ParsedReceipt(original_text=text)
    lines = _lines(text)
    if not lines or " ".join(lines[0][1].casefold().split()) != "rewe markt gmbh":
        return result
    result.merchant = "rewe"
    headers = [index for index, (_, label, _) in enumerate(lines) if label == "EUR"]
    totals = [
        (index, match)
        for index, (_, label, _) in enumerate(lines)
        if (match := REWE_TOTAL.fullmatch(label)) is not None
    ]
    if len(headers) != 1 or len(totals) != 1 or totals[0][0] <= headers[0] + 1:
        result.review_reasons.append("REWE-Positionsbereich oder Bonendbetrag nicht eindeutig.")
        return result
    header = headers[0]
    if header >= 3:
        street, city = (" ".join(line[1].split()) for line in lines[1:3])
        address = f"{street}, {city}"
        if STREET_ADDRESS.fullmatch(street) and POSTAL_ADDRESS.fullmatch(city) and len(address) <= 240:
            result.branch = address
    if not result.branch:
        result.review_reasons.append("REWE-Marktadresse im Belegkopf nicht eindeutig erkannt.")
    total_index, total = totals[0]
    result.total = decimal_german(total["amount"])
    _rewe_footer(lines[total_index + 1:], result)
    _parse_items(lines[header + 1:total_index], result, rewe=True)
    _reconcile(result)
    return result


def parse_aldi_sued(text):
    result = ParsedReceipt(original_text=text)
    lines = _lines(text)
    if not lines or not ALDI_HEADER.fullmatch(lines[0][1]):
        return result
    result.merchant = "aldi_sued"
    if (
        len(lines) < 4 or lines[3][1] != "EUR"
        or not STREET_ADDRESS.fullmatch(lines[1][1]) or not POSTAL_ADDRESS.fullmatch(lines[2][1])
        or len(branch := f"{lines[1][1]}, {lines[2][1]}") > 255
    ):
        result.review_reasons.append("ALDI-Süd-Filiale oder Positionsbeginn nicht eindeutig erkannt.")
        return result
    result.branch = branch
    totals = [
        (index, match) for index, (_, label, _) in enumerate(lines)
        if (match := ALDI_TOTAL.fullmatch(label)) is not None
    ]
    if len(totals) != 1 or totals[0][0] <= 4:
        result.review_reasons.append("ALDI-Süd-Bonendbetrag nicht eindeutig erkannt.")
        return result
    total_index, total = totals[0]
    result.total = decimal_german(total["amount"])
    card_headers = [
        index for index, (_, label, _) in enumerate(lines[4:total_index], start=4)
        if ALDI_CARD_HEADER.fullmatch(label)
    ]
    if len(card_headers) > 1:
        result.review_reasons.append("ALDI-Süd-Kartenzahlungsbeleg nicht eindeutig erkannt.")
    positions_end = card_headers[0] if card_headers else total_index
    identities = {
        (match["register"].upper(), match["bon"], match["date"])
        for _, label, _ in lines[total_index + 1:]
        if (match := ALDI_FOOTER.fullmatch(label)) is not None
    }
    if len(identities) == 1:
        register, bon, purchase_date = identities.pop()
        _set_purchase_date(result, purchase_date)
        result.receipt_number = f"{register}/{bon}"
    else:
        result.review_reasons.append("ALDI-Süd-Einkaufsdatum oder Bonnummer nicht eindeutig erkannt.")
    _parse_items(lines[4:positions_end], result)
    _reconcile(result)
    return result


def parse_colosseo(text):
    result = ParsedReceipt(original_text=text)
    lines = [entry for entry in _lines(text) if not COLOSSEO_DIVIDER.fullmatch(entry[1])]
    labels = [line for _, line, _ in lines]
    if [label.casefold() for label in labels[:2]] != ["ristorante", "colosseo"]:
        return result
    result.merchant = "colosseo"
    if (
        len(labels) < 4 or not STREET_ADDRESS.fullmatch(labels[2]) or not COLOSSEO_ADDRESS.fullmatch(labels[3])
        or len(branch := f"{labels[2]}, {labels[3]}") > 255
    ):
        result.review_reasons.append("Colosseo-Adresse im Belegkopf nicht eindeutig erkannt.")
        return result
    result.branch = branch

    dates = [match["date"] for label in labels if (match := COLOSSEO_DATE.fullmatch(label))]
    numbers = [match["number"] for label in labels if (match := COLOSSEO_NUMBER.fullmatch(label))]
    if len(dates) != 1 or len(numbers) != 1:
        result.review_reasons.append("Colosseo-Einkaufsdatum oder Rechnungsnummer nicht eindeutig erkannt.")
    else:
        _set_purchase_date(result, dates[0].replace("/", "."))
        result.receipt_number = numbers[0]

    starts = [index for index, label in enumerate(labels) if COLOSSEO_TAX_ID.fullmatch(label)]
    totals = [(index, match) for index, label in enumerate(labels) if (match := COLOSSEO_TOTAL.fullmatch(label))]
    if len(starts) != 1 or len(totals) != 1 or totals[0][0] <= starts[0] + 1:
        result.review_reasons.append("Colosseo-Positionsbereich oder Bonendbetrag nicht eindeutig erkannt.")
        return result
    start = starts[0] + 1
    if labels[start].casefold() == "manager":
        start += 1
    total_index, total = totals[0]
    result.total = Decimal(total["amount"].replace(",", "."))
    tax_total = Decimal("0")
    found_tax = False
    for index, label, raw in lines[start:total_index]:
        if tax := COLOSSEO_TAX.fullmatch(label):
            found_tax = True
            tax_total += Decimal(tax["net"].replace(",", ".")) + Decimal(tax["tax"].replace(",", "."))
            continue
        item = COLOSSEO_ITEM.fullmatch(label)
        if found_tax or not item or len(item["label"]) > 255:
            result.review_reasons.append(f"Unbekanntes Colosseo-Positionsformat in Zeile {index}.")
            continue
        amount = Decimal(item["amount"].replace(",", "."))
        product = ParsedLine("product", item["label"], amount, raw, index, index, quantity_unit="St")
        count = {"quantity": item["quantity"], "price": item["price"].replace(".", ",")}
        _set_count(product, count, index, result.review_reasons)
        result.lines.append(product)
    if not found_tax or tax_total != result.total:
        result.review_reasons.append("Die Colosseo-Steueraufteilung ergibt den Bonendbetrag nicht centgenau.")
    _reconcile(result)
    return result


def _parse_mpreis_items(positions, result):
    gross_by_code = {}
    for index, label, raw in positions:
        if re.fullmatch(r"[-=]{3,}", label):
            continue
        count = MPREIS_COUNT.fullmatch(label)
        match = count or MPREIS_ITEM.fullmatch(label)
        if (
            not match or len(match["label"]) > 255
            or MPREIS_PRICE_SUFFIX.search(match["label"])
            or (not count and MPREIS_INCOMPLETE_COUNT.search(match["label"]))
        ):
            result.review_reasons.append(f"Unbekanntes MPREIS-Positionsformat in Zeile {index}.")
            continue

        description = match["label"]
        amount = decimal_german(match["amount"])
        kind = _line_kind(description, amount, result.merchant)
        if kind == "deposit":
            description = description.removeprefix("+").lstrip()
        item = ParsedLine(kind, description, amount, raw, index, index)
        if count:
            quantity = decimal_german(count["quantity"])
            price = decimal_german(count["price"])
            unit = {"ST": "St", "TY": "St", "KG": "kg", "L": "l"}[count["unit"].upper()]
            if (
                quantity <= 0 or price < 0 or not _quantity_fits(quantity, price, amount)
                or (unit == "St" and quantity != quantity.to_integral_value())
            ):
                result.review_reasons.append(f"Menge und Preis ergeben den Betrag in Zeile {index} nicht.")
        else:
            quantity, unit, price = Decimal("1"), "St", abs(amount)
        if kind != "discount":
            item.quantity, item.quantity_unit, item.unit_price = quantity, unit, price
        if kind == "product" and unit == "St":
            item.pack_size, item.pack_unit = _multipack(description)
        result.lines.append(item)
        code = match["tax"].upper()
        gross_by_code[code] = gross_by_code.get(code, Decimal("0")) + amount
    return gross_by_code


def _mpreis_footer(footer, result, store, gross_by_code):
    labels = [label for _, label, _ in footer]
    headers = [i for i, label in enumerate(labels) if MPREIS_FOOTER_HEADER.fullmatch(label)]
    identities = [(i, match) for i, label in enumerate(labels) if (match := MPREIS_FOOTER.fullmatch(label))]
    if len(headers) != 1 or len(identities) != 1 or identities[0][0] != headers[0] + 1:
        result.review_reasons.append("MPREIS-Einkaufsdatum oder Bonkennung nicht eindeutig erkannt.")
    else:
        _, identity = identities[0]
        if int(identity["store"]) != int(store):
            result.review_reasons.append("Die MPREIS-Filialnummern im Beleg stimmen nicht überein.")
        _set_purchase_date(result, identity["date"])
        result.receipt_number = f"{int(identity['store'])}/{identity['register']}/{identity['bon']}"

    payments = [label for label in labels if re.match(r"KARTENZAHLUNG\b", label, re.I)]
    if payments and (
        len(payments) != 1 or not (payment := MPREIS_PAYMENT.fullmatch(payments[0]))
        or decimal_german(payment["amount"]) != result.total
    ):
        result.review_reasons.append("Die MPREIS-Kartenzahlung stimmt nicht mit dem Bonendbetrag überein.")

    tax_headers = [i for i, label in enumerate(labels) if re.match(r"Steuern\b", label, re.I)]
    tax_rows = [(i, match) for i, label in enumerate(labels) if (match := MPREIS_TAX_ROW.fullmatch(label))]
    if not tax_headers and not tax_rows:
        return
    printed_gross = {}
    if (
        len(tax_headers) != 1 or not MPREIS_TAX_HEADER.fullmatch(labels[tax_headers[0]])
        or [i for i, _ in tax_rows] != list(range(tax_headers[0] + 1, tax_headers[0] + 1 + len(tax_rows)))
    ):
        result.review_reasons.append("Die MPREIS-Steueraufteilung ist nicht eindeutig.")
        return
    for _, row in tax_rows:
        net, tax, gross = (decimal_german(row[key]) for key in ("net", "tax", "gross"))
        if row["code"] in printed_gross or net + tax != gross:
            result.review_reasons.append("Die MPREIS-Steueraufteilung ist nicht eindeutig.")
            return
        printed_gross[row["code"]] = gross
    if not tax_rows or printed_gross != gross_by_code:
        result.review_reasons.append("Die MPREIS-Steueraufteilung stimmt nicht centgenau mit den Positionen überein.")


def parse_mpreis(text):
    result = ParsedReceipt(original_text=text)
    lines = _lines(text)
    if not lines or not MPREIS_COMPANY.fullmatch(MPREIS_CONTACT.split(lines[0][1], maxsplit=1)[0].rstrip(",")):
        return result
    result.merchant = "mpreis"
    headers = [i for i, (_, label, _) in enumerate(lines) if MPREIS_HEADER.fullmatch(label)]
    totals = [
        (i, MPREIS_TOTAL.fullmatch(label)) for i, (_, label, _) in enumerate(lines)
        if re.match(r"ENDSUMME\b", label, re.I)
    ]
    if len(headers) != 1 or len(totals) != 1 or not totals[0][1] or totals[0][0] <= headers[0] + 1:
        result.review_reasons.append("MPREIS-Positionsbereich oder Bonendbetrag nicht eindeutig.")
        return result
    header = headers[0]
    branches = [
        (i, match) for i, (_, label, _) in enumerate(lines[:header])
        if (match := MPREIS_BRANCH.fullmatch(MPREIS_CONTACT.split(label, maxsplit=1)[0].rstrip(",")))
    ]
    if len(branches) != 1 or branches[0][0] + 1 >= header:
        result.review_reasons.append("MPREIS-Filiale im Belegkopf nicht eindeutig erkannt.")
        return result
    branch_index, branch_match = branches[0]
    store = branch_match["store"]
    address = MPREIS_CONTACT.split(lines[branch_index + 1][1], maxsplit=1)[0].rstrip(",")
    address = " ".join(address.split())
    branch = f"Filiale MPREIS {store}, {address}"
    if not MPREIS_ADDRESS.fullmatch(address) or len(branch) > 255:
        result.review_reasons.append("MPREIS-Filialadresse im Belegkopf nicht eindeutig erkannt.")
        return result
    result.branch = branch

    total_index, total = totals[0]
    result.total = decimal_german(total["amount"])
    gross_by_code = _parse_mpreis_items(lines[header + 1:total_index], result)
    _mpreis_footer(lines[total_index + 1:], result, store, gross_by_code)
    _reconcile(result)
    return result


def parse_sport_woell(text):
    result = ParsedReceipt(original_text=text)
    lines = _lines(text)
    if not lines or not SPORT_WOELL_HEADER.fullmatch(lines[0][1]):
        return result
    result.merchant = "sport_woell"

    if (
        len(lines) < 3 or not SPORT_WOELL_STREET.fullmatch(lines[1][1])
        or not SPORT_WOELL_CITY.fullmatch(lines[2][1])
    ):
        result.review_reasons.append("Sport-Wöll-Adresse im Belegkopf nicht eindeutig erkannt.")
        return result
    result.branch = "Tristenaustraße 3, A-6213 Pertisau"

    if (
        len(lines) < 5 or not SPORT_WOELL_DATE.fullmatch(lines[3][1])
        or not (number := SPORT_WOELL_NUMBER.fullmatch(lines[4][1]))
    ):
        result.review_reasons.append("Sport-Wöll-Einkaufsdatum oder Bonnummer nicht eindeutig erkannt.")
        return result
    _set_purchase_date(result, lines[3][1].replace("/", "."))
    result.receipt_number = number["number"]

    start = 5
    if len(lines) > start and SPORT_WOELL_TIME.fullmatch(lines[start][1]):
        start += 1
    totals = [
        (i, SPORT_WOELL_TOTAL.fullmatch(label)) for i, (_, label, _) in enumerate(lines)
        if re.match(r"Summe\b", label, re.I)
    ]
    if len(totals) != 1 or not totals[0][1] or totals[0][0] <= start:
        result.review_reasons.append("Sport-Wöll-Positionsbereich oder Bonendbetrag nicht eindeutig erkannt.")
        return result
    end, total = totals[0]
    result.total = decimal_german(total["amount"])
    for index, label, raw in lines[start:end]:
        item = SPORT_WOELL_ITEM.fullmatch(label)
        if not item or len(item["label"]) > 255 or (amount := decimal_german(item["amount"])) < 0:
            result.review_reasons.append(f"Unbekanntes Sport-Wöll-Positionsformat in Zeile {index}.")
            continue
        result.lines.append(
            ParsedLine(
                "product", item["label"], amount, raw, index, index,
                quantity=Decimal("1"), quantity_unit="St", unit_price=amount,
            )
        )
    _reconcile(result)
    return result


RESTAURANT_SCANS = {
    "Landgasthof Hotel Fischerwirt": ("fischerwirt", "A-6215 Achenkirch 15"),
    "Gasthof Dorfwirt": ("dorfwirt", "A-6213 Pertisau 31a"),
}


def parse_restaurant_scan(text):
    """Checked transcription with quantity, unit price and printed line total."""
    result = ParsedReceipt(original_text=text)
    lines = _lines(text)
    if not lines or lines[0][1] not in RESTAURANT_SCANS:
        return result
    result.merchant, address = RESTAURANT_SCANS[lines[0][1]]
    if len(lines) < 5 or lines[1][1] != address:
        result.review_reasons.append("Restaurantadresse oder Rechnungsdaten fehlen.")
        return result
    result.branch = address
    header = re.fullmatch(
        r"Rechnung ([0-9]{1,16}) (\d{2}\.\d{2}\.\d{4}) ((?:[01]\d|2[0-3]):[0-5]\d)", lines[2][1],
    )
    total = re.fullmatch(r"Summe ([0-9]{1,9},[0-9]{2})", lines[-1][1])
    if not header or not total:
        result.review_reasons.append("Rechnungsnummer, Datum oder Summe nicht eindeutig.")
        return result
    result.receipt_number = header[1]
    _set_purchase_date(result, header[2])
    result.receipt_time = time.fromisoformat(header[3])
    result.total = decimal_german(total[1])
    for index, label, raw in lines[3:-1]:
        match = re.fullmatch(r"([1-9][0-9]{0,5})x (.{1,255}?) ([0-9]{1,9},[0-9]{2}) ([0-9]{1,9},[0-9]{2})", label)
        if not match or Decimal(match[1]) * decimal_german(match[3]) != decimal_german(match[4]):
            result.review_reasons.append(f"Unklare Restaurantposition in Zeile {index}.")
            continue
        result.lines.append(ParsedLine(
            "product", match[2], decimal_german(match[4]), raw, index, index,
            quantity=Decimal(match[1]), quantity_unit="St", unit_price=decimal_german(match[3]),
        ))
    _reconcile(result)
    return result


def parse_receipt(text):
    if has_netto_header_v1(text):
        return parse_netto(text)
    for parse in (parse_rewe, parse_aldi_sued, parse_edeka, parse_colosseo, parse_mpreis, parse_sport_woell,
                  parse_restaurant_scan):
        parsed = parse(text)
        if parsed.merchant:
            return parsed
    return parse_netto(text)


def _reconcile(result):
    if not result.lines or sum((line.amount for line in result.lines), Decimal("0")) != result.total:
        result.review_reasons.append("Die Positionen ergeben den Bonendbetrag nicht centgenau.")
    for discount_index, product_index in article_discounts(result.lines, result.merchant).items():
        product = result.lines[product_index]
        product.discounted = True
        product.discount_amount += result.lines[discount_index].amount


def is_netto_free_discount(merchant, description, amount):
    return merchant == "netto" and description.strip().casefold() == NETTO_FREE_DISCOUNT and amount < 0


def article_discounts(lines, merchant):
    """Map each attributable discount row to its product row by list index."""
    product_indices = {}
    for index, line in enumerate(lines):
        if line.kind == "product":
            product_indices.setdefault(line.description.casefold(), []).append(index)

    assigned = {}
    totals = {}
    for index, discount in enumerate(lines):
        if discount.amount >= 0:
            continue
        if is_netto_free_discount(merchant, discount.description, discount.amount):
            # Older Netto imports stored GRATIS as a generic return row.
            if discount.kind not in {"discount", "return"} or not index:
                continue
            previous = lines[index - 1]
            if (
                previous.kind != "product" or previous.amount != -discount.amount
                or not previous.source_end or discount.source_start != previous.source_end + 1
            ):
                continue
            product_index = index - 1
        elif discount.kind == "discount":
            prefix, separator, label = discount.description.partition(":")
            if not separator or not DISCOUNT.fullmatch(prefix.strip()):
                continue
            candidates = product_indices.get(label.strip().casefold(), [])
            if len(candidates) != 1:
                continue
            product_index = candidates[0]
        else:
            continue
        assigned[index] = product_index
        totals[product_index] = totals.get(product_index, Decimal("0")) + discount.amount
    return {
        discount_index: product_index for discount_index, product_index in assigned.items()
        if lines[product_index].amount + totals[product_index] >= 0
    }
