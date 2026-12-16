"""Read recipes from common exchange formats into neutral drafts.

Supported: schema.org Recipe (JSON-LD, also embedded in HTML), Paprika
(.paprikarecipes/.paprikarecipe), Mealie and Tandoor exports (JSON or ZIP),
Meal-Master, Cooklang and plain text. Nothing here touches the network or
the database; see recipe_fetch.py for downloading a page.
"""

import base64
import binascii
import html
import io
import json
import re
import zipfile
import zlib
from dataclasses import dataclass, field
from html.parser import HTMLParser

MAX_RECIPES = 500
MAX_UNPACKED_BYTES = 200 * 1024 * 1024
MAX_MEMBER_BYTES = 30 * 1024 * 1024
MAX_ZIP_ENTRIES = 5000
MAX_NAME = 300
MAX_LINES = 200
MAX_LINE = 1000
MAX_TAGS = 12
MAX_SOURCE = 500
MAX_NOTES = 5000
MAX_TEXT_BYTES = 2 * 1024 * 1024


class ImportError_(ValueError):
    """A file or text that cannot be read as a recipe; the message is shown to the user."""


@dataclass
class RecipeDraft:
    name: str = ""
    servings: int | None = None
    total_minutes: int | None = None
    source: str = ""
    ingredients: list = field(default_factory=list)
    steps: list = field(default_factory=list)
    notes: str = ""
    tags: list = field(default_factory=list)
    photo: bytes | None = None
    image_url: str = ""

    def cleaned(self):
        self.name = _one_line(self.name)[:MAX_NAME]
        self.ingredients = _clean_lines(self.ingredients)
        self.steps = _clean_lines(self.steps)
        self.notes = _block(self.notes)[:MAX_NOTES]
        self.source = _one_line(self.source)[:MAX_SOURCE]
        tags = {}
        for tag in self.tags:
            tag = _one_line(tag)[:40]
            if tag:
                tags.setdefault(tag.casefold(), tag)
        self.tags = list(tags.values())[:MAX_TAGS]
        if self.servings is not None and not 1 <= self.servings <= 99:
            self.servings = None
        if self.total_minutes is not None and not 1 <= self.total_minutes <= 6000:
            self.total_minutes = None
        if not self.name:
            self.name = (self.ingredients or self.steps or ["Importiertes Rezept"])[0][:80]
        return self

    @property
    def is_empty(self):
        return not (self.ingredients or self.steps or self.notes)

    def as_data(self):
        return {
            "name": self.name, "servings": self.servings, "total_minutes": self.total_minutes,
            "source": self.source, "ingredients": self.ingredients, "steps": self.steps,
            "notes": self.notes, "tags": self.tags,
        }


# ---------------------------------------------------------------- helpers

_TAG_RE = re.compile(r"<[^<>]{0,2000}>")


def _strip_html(value):
    value = re.sub(r"(?i)<br\s*/?>|</p>|</li>", "\n", value)
    return html.unescape(_TAG_RE.sub("", value))


def _one_line(value):
    return " ".join(_strip_html(str(value or "")).split())


def _block(value):
    lines = [" ".join(line.split()) for line in _strip_html(str(value or "")).replace("\r", "\n").split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _clean_lines(lines):
    result = []
    for line in lines:
        line = _one_line(line)[:MAX_LINE]
        if line:
            result.append(line)
    return result[:MAX_LINES]


def _split_lines(value):
    return [line for line in _block(value).split("\n") if line.strip()]


def _first_int(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value) if 0 < value < 10_000 else None
    if isinstance(value, list):
        for item in value:
            number = _first_int(item)
            if number:
                return number
        return None
    match = re.search(r"\d{1,3}", str(value or ""))
    return int(match.group()) if match else None


_ISO_DURATION = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:[\d.]+S)?)?$", re.I)
_TEXT_HOURS = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:h\b|std|stunde|hour|hr)", re.I)
_TEXT_MINUTES = re.compile(r"(\d+)\s*(?:m\b|min)", re.I)


def minutes(value):
    """Minutes from an ISO 8601 duration (PT1H30M), a number or text like '1 Std. 20 Min.'."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value) if 0 < value < 100_000 else None
    if not isinstance(value, str):
        return None
    text = value.strip()
    iso = _ISO_DURATION.match(text)
    if iso and any(iso.groups()):
        days, hours, mins = (int(part or 0) for part in iso.groups())
        return days * 1440 + hours * 60 + mins or None
    total = 0
    hours = _TEXT_HOURS.search(text)
    if hours:
        total += round(float(hours.group(1).replace(",", ".")) * 60)
    mins = _TEXT_MINUTES.search(text)
    if mins:
        total += int(mins.group(1))
    if not total and re.fullmatch(r"\d{1,4}", text):
        total = int(text)
    return total or None


def _names(value):
    """Tags from a comma separated string, a list of strings or a list of {'name': ...}."""
    if not value:
        return []
    if isinstance(value, str):
        return [part for part in re.split(r"[,;]", value) if part.strip()]
    if isinstance(value, dict):
        value = [value]
    result = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, dict):
            item = item.get("name") or item.get("title") or ""
        if isinstance(item, str) and item.strip():
            result.append(item)
    return result


# ---------------------------------------------------------- schema.org JSON-LD


def _types(node):
    kind = node.get("@type", "")
    if isinstance(kind, list):
        return {str(item) for item in kind}
    return {str(kind)}


def _find_recipes(data, found, depth=0):
    if depth > 8 or len(found) >= MAX_RECIPES:
        return
    if isinstance(data, list):
        for item in data:
            _find_recipes(item, found, depth + 1)
    elif isinstance(data, dict):
        if "Recipe" in _types(data) or "schema:Recipe" in _types(data):
            found.append(data)
            return
        for key in ("@graph", "mainEntity", "itemListElement", "item", "hasPart"):
            if key in data:
                _find_recipes(data[key], found, depth + 1)


def _instructions(value, steps, depth=0):
    if depth > 4 or not value:
        return
    if isinstance(value, str):
        steps.extend(_split_lines(value))
    elif isinstance(value, list):
        for item in value:
            _instructions(item, steps, depth + 1)
    elif isinstance(value, dict):
        if "itemListElement" in value:
            if value.get("name") and "HowToSection" in _types(value):
                steps.append(f"{_one_line(value['name'])}:")
            _instructions(value["itemListElement"], steps, depth + 1)
        else:
            text = value.get("text") or value.get("name") or value.get("description")
            if text:
                steps.extend(_split_lines(text))


def _ingredient_text(item):
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        # Mealie: display/originalText; otherwise build from parts.
        for key in ("display", "originalText", "text"):
            if item.get(key):
                return item[key]
        parts = [item.get("quantity"), _unit_name(item.get("unit")), _unit_name(item.get("food")), item.get("note")]
        return " ".join(str(part) for part in parts if part not in (None, "", 0))
    return ""


def _unit_name(value):
    if isinstance(value, dict):
        return value.get("name") or ""
    return value or ""


def _image_url(value, depth=0):
    if depth > 3:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list) and value:
        return _image_url(value[0], depth + 1)
    if isinstance(value, dict):
        return _image_url(value.get("url") or value.get("contentUrl") or "", depth + 1)
    return ""


def from_schema(node):
    ingredients = node.get("recipeIngredient") or node.get("ingredients") or []
    if isinstance(ingredients, str):
        ingredients = _split_lines(ingredients)
    elif not isinstance(ingredients, list):
        ingredients = []
    steps = []
    _instructions(node.get("recipeInstructions"), steps)
    notes = []
    if node.get("description"):
        notes.append(_block(node["description"]))
    for note in node.get("notes") if isinstance(node.get("notes"), list) else []:  # Mealie
        if isinstance(note, dict):
            notes.append(_block(" ".join(filter(None, [note.get("title"), note.get("text")]))))
    source = node.get("url") or node.get("orgURL") or node.get("isBasedOn") or ""
    if isinstance(source, dict):
        source = source.get("url") or source.get("name") or ""
    if not source:
        author = node.get("author")
        if isinstance(author, list) and author:
            author = author[0]
        if isinstance(author, dict):
            author = author.get("name")
        source = author if isinstance(author, str) else ""
    total = minutes(node.get("totalTime"))
    if not total:
        total = (minutes(node.get("prepTime")) or 0) + (minutes(node.get("cookTime")) or 0) or None
    return RecipeDraft(
        name=node.get("name") or node.get("headline") or "",
        servings=_first_int(node.get("recipeServings") or node.get("recipeYield")),
        total_minutes=total,
        source=source if isinstance(source, str) else "",
        ingredients=[_ingredient_text(item) for item in ingredients if item],
        steps=steps,
        notes="\n\n".join(note for note in notes if note),
        tags=_names(node.get("keywords")) + _names(node.get("tags"))
        + _names(node.get("recipeCategory")) + _names(node.get("recipeCuisine")),
        image_url=_image_url(node.get("image")),
    )


def from_json(data):
    if isinstance(data, dict) and _is_tandoor(data):
        return [from_tandoor(data)]
    if isinstance(data, dict) and _is_paprika(data):
        return [from_paprika(data)]
    found = []
    _find_recipes(data, found)
    if not found and isinstance(data, dict) and data.get("name") and (
        "recipeIngredient" in data or "recipeInstructions" in data
    ):
        found = [data]  # Mealie export without @type
    if not found and isinstance(data, list) and all(isinstance(item, dict) for item in data):
        drafts = []
        for item in data[:MAX_RECIPES]:
            drafts.extend(from_json(item))
        return drafts
    return [from_schema(node) for node in found]


class _JsonLdParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.title = ""
        self._in_ld = False
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and (attrs.get("type") or "").split(";")[0].strip().lower() == "application/ld+json":
            self._in_ld = True
            self.blocks.append("")
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "script":
            self._in_ld = False
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_ld:
            self.blocks[-1] += data
        elif self._in_title and len(self.title) < 500:
            self.title += data


def from_html(text):
    parser = _JsonLdParser()
    parser.feed(text)
    drafts = []
    for block in parser.blocks:
        try:
            data = json.loads(block, strict=False)
        except ValueError:
            continue
        drafts.extend(from_json(data))
    return drafts


# ---------------------------------------------------------------- Paprika


def _is_paprika(data):
    return "directions" in data and "ingredients" in data and "name" in data


def from_paprika(data):
    total = minutes(data.get("total_time"))
    if not total:
        total = (minutes(data.get("prep_time")) or 0) + (minutes(data.get("cook_time")) or 0) or None
    photo = None
    if isinstance(data.get("photo_data"), str):
        try:
            photo = base64.b64decode(data["photo_data"], validate=False)
        except (binascii.Error, ValueError):
            photo = None
    return RecipeDraft(
        name=data.get("name") or "",
        servings=_first_int(data.get("servings")),
        total_minutes=total,
        source=data.get("source_url") or data.get("source") or "",
        ingredients=_split_lines(data.get("ingredients") or ""),
        steps=_split_lines(data.get("directions") or ""),
        notes=data.get("notes") or "",
        tags=_names(data.get("categories")),
        photo=photo,
    )


def gunzip(raw, limit=MAX_MEMBER_BYTES):
    """Decompress gzip data without ever holding more than `limit` bytes."""
    inflater = zlib.decompressobj(31)
    try:
        data = inflater.decompress(raw, limit + 1)
    except zlib.error as error:
        raise ImportError_("Die komprimierte Datei ist beschädigt.") from error
    if len(data) > limit or inflater.unconsumed_tail:
        raise ImportError_("Die Datei ist entpackt zu groß.")
    return data


def _paprika_member(raw):
    if raw[:2] == b"\x1f\x8b":
        raw = gunzip(raw)
    data = _load_json(raw)
    if not isinstance(data, dict):
        raise ImportError_("Die Paprika-Datei ist nicht lesbar.")
    return from_paprika(data)


# ---------------------------------------------------------------- Tandoor


def _is_tandoor(data):
    return isinstance(data.get("steps"), list) and "name" in data and (
        "working_time" in data or "keywords" in data or "servings" in data
    )


def from_tandoor(data):
    ingredients, steps = [], []
    for step in data.get("steps") or []:
        if not isinstance(step, dict):
            continue
        for item in step.get("ingredients") or []:
            if not isinstance(item, dict):
                continue
            food = _unit_name(item.get("food"))
            if item.get("is_header"):
                ingredients.append(f"{food or item.get('note', '')}:")
                continue
            amount = item.get("amount")
            if isinstance(amount, float) and amount.is_integer():
                amount = int(amount)
            parts = [] if item.get("no_amount") or not amount else [str(amount).replace(".", ",")]
            parts += [_unit_name(item.get("unit")), food]
            line = " ".join(part for part in parts if part)
            if item.get("note"):
                line += f", {item['note']}"
            ingredients.append(line)
        if step.get("instruction"):
            steps.extend(_split_lines(step["instruction"]))
    total = sum(value for value in (data.get("working_time"), data.get("waiting_time"))
                if isinstance(value, int) and not isinstance(value, bool) and 0 < value < 100_000)
    return RecipeDraft(
        name=data.get("name") or "",
        servings=_first_int(data.get("servings")),
        total_minutes=total if isinstance(total, int) and total > 0 else None,
        source=data.get("source_url") or "",
        ingredients=ingredients,
        steps=steps,
        notes=data.get("description") or "",
        tags=_names(data.get("keywords")),
    )


# -------------------------------------------------------------- Meal-Master

_MM_START = re.compile(r"^(?:MMMMM|-----).*Meal-Master", re.I)
_MM_END = re.compile(r"^(?:MMMMM|-----)\s*$")
_MM_UNITS = {
    "x": "", "ea": "", "": "", "t": "TL", "ts": "TL", "T": "EL", "tb": "EL", "c": "Tasse", "pn": "Prise",
    "ds": "Spritzer", "dr": "Tropfen", "lb": "lb", "oz": "oz", "g": "g", "kg": "kg", "ml": "ml", "l": "l",
    "cl": "cl", "dl": "dl", "pk": "Pck.", "cn": "Dose", "sm": "klein", "md": "mittel", "lg": "groß",
    "sl": "Scheibe", "cb": "ccm", "pt": "pt", "qt": "qt", "ga": "gal", "fl": "fl oz", "mg": "mg",
}
_MM_INGREDIENT = re.compile(r"^(?P<qty>[\d ./]{0,7})\s(?P<unit>[A-Za-z ]{2})\s(?P<text>.*)$")


def is_meal_master(text):
    return any(_MM_START.match(line) for line in text.splitlines()[:50])


def _mm_ingredient(line):
    match = _MM_INGREDIENT.match(line.rstrip())
    if not match or not match["text"].strip():
        return line.strip()
    unit = _MM_UNITS.get(match["unit"].strip(), match["unit"].strip())
    return " ".join(part for part in (match["qty"].strip(), unit, match["text"].strip()) if part)


def from_meal_master(text):
    drafts, current, state = [], None, None
    paragraph_break = True
    for raw in text.splitlines():
        line = raw.rstrip()
        if _MM_START.match(line):
            current, state, paragraph_break = RecipeDraft(), "header", True
            continue
        if current is None:
            continue
        if _MM_END.match(line):
            drafts.append(current)
            current = None
            if len(drafts) >= MAX_RECIPES:
                break
            continue
        stripped = line.strip()
        if state == "header":
            key, _, value = stripped.partition(":")
            if key.lower() == "title":
                current.name = value
            elif key.lower() == "categories":
                current.tags = [tag for tag in value.split(",") if tag.strip().lower() != "none"]
            elif key.lower() in ("yield", "servings"):
                current.servings = _first_int(value)
            elif current.name and not stripped:
                state = "ingredients"
            continue
        if state == "ingredients":
            if not stripped:
                if current.ingredients:
                    state = "directions"
                continue
            if re.match(r"^(?:MMMMM|-----).*-----", stripped):
                current.ingredients.append(f"{stripped.strip('-M ')}:")
                continue
            columns = [line]
            if len(line) > 41 and line[39:41] == "  " and _MM_INGREDIENT.match(line[41:]):
                columns = [line[:41], line[41:]]
            for column in columns:
                if re.match(r"^\s{7,}\s?\S{0,2}\s+-", column):
                    if current.ingredients:
                        current.ingredients[-1] += " " + column.split("-", 1)[1].strip()
                elif column.strip():
                    current.ingredients.append(_mm_ingredient(column))
            continue
        if not stripped:
            paragraph_break = True
        elif current.steps and not paragraph_break and not current.steps[-1].endswith((".", "!", ":")):
            current.steps[-1] += " " + stripped
        else:
            current.steps.append(stripped)
            paragraph_break = False
    if current is not None and (current.ingredients or current.steps):
        drafts.append(current)
    return drafts


# ---------------------------------------------------------------- Cooklang

_COOK_INGREDIENT = re.compile(r"@(?P<name>[^@#~{}\n]+?)\{(?P<amount>[^}]*)\}|@(?P<word>[\w-]+)")
_COOK_WARE = re.compile(r"#(?P<name>[^@#~{}\n]+?)\{[^}]*\}|#(?P<word>[\w-]+)")
_COOK_TIMER = re.compile(r"~(?P<name>[^@#~{}\n]*)\{(?P<amount>[^}]*)\}")


def is_cooklang(text):
    return bool(re.search(r"@[^@\s{}][^@{}\n]*\{|^>>\s*\w+\s*:", text, re.M))


def _strip_block_comments(text):
    parts, position = [], 0
    while True:
        start = text.find("[-", position)
        if start < 0:
            parts.append(text[position:])
            return "".join(parts)
        end = text.find("-]", start + 2)
        if end < 0:
            parts.append(text[position:])
            return "".join(parts)
        parts.append(text[position:start])
        position = end + 2


def _cook_amount(amount):
    quantity, _, unit = amount.partition("%")
    return " ".join(part.strip() for part in (quantity, unit) if part.strip())


def from_cooklang(text, name=""):
    draft = RecipeDraft(name=name)
    body = text
    front = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.S)
    meta = {}
    if front:
        body = text[front.end():]
        for line in front.group(1).splitlines():
            key, _, value = line.partition(":")
            meta[key.strip().lower()] = value.strip().strip("\"'")
    body = _strip_block_comments(body)
    paragraphs, current = [], []
    for line in body.splitlines():
        stripped = line.strip()
        meta_line = re.match(r"^>>\s*([^:]+):\s*(.*)$", stripped)
        if meta_line:
            meta[meta_line.group(1).strip().lower()] = meta_line.group(2).strip()
            continue
        stripped = re.sub(r"\s--.*$|^--.*$", "", stripped).strip()
        if not stripped or re.match(r"^=+.*=*$", stripped):
            if current:
                paragraphs.append(" ".join(current))
                current = []
            if stripped.startswith("="):
                section = stripped.strip("= ").strip()
                if section:
                    paragraphs.append(f"{section}:")
            continue
        current.append(stripped)
    if current:
        paragraphs.append(" ".join(current))

    for paragraph in paragraphs:
        for match in _COOK_INGREDIENT.finditer(paragraph):
            ingredient = (match["name"] or match["word"]).strip()
            amount = _cook_amount(match["amount"] or "")
            draft.ingredients.append(f"{amount} {ingredient}".strip())
        step = _COOK_INGREDIENT.sub(lambda m: (m["name"] or m["word"]).strip(), paragraph)
        step = _COOK_WARE.sub(lambda m: (m["name"] or m["word"]).strip(), step)
        step = _COOK_TIMER.sub(lambda m: _cook_amount(m["amount"]) or m["name"], step)
        draft.steps.append(step)

    draft.name = meta.get("title") or meta.get("name") or draft.name
    draft.servings = _first_int(meta.get("servings") or meta.get("serves") or meta.get("yield"))
    draft.total_minutes = minutes(meta.get("time") or meta.get("total time") or meta.get("duration"))
    draft.source = meta.get("source") or meta.get("source.url") or ""
    draft.tags = _names(meta.get("tags", "").strip("[]"))
    draft.notes = meta.get("description", "")
    return draft


# ---------------------------------------------------------------- plain text

_HEADINGS = {
    "ingredients": re.compile(r"^(?:zutaten|ingredients|einkaufsliste|man braucht|für den teig|"
                              r"für die soße|für die sauce)\b.*:?$", re.I),
    "steps": re.compile(r"^(?:zubereitung|anleitung|so geht'?s|so wird'?s gemacht|arbeitsschritte|"
                        r"instructions|directions|method|preparation)\b.*:?$", re.I),
    "notes": re.compile(r"^(?:tipps?|hinweise?|notizen|anmerkungen?|notes?|variante)\b.*:?$", re.I),
}
_SERVINGS_TEXT = re.compile(r"(?:für|zutaten für|ergibt|serves|servings?|portionen?:?)\s*(\d{1,2})\s*"
                            r"(?:portionen|personen|stück|people|servings)?", re.I)
_TIME_TEXT = re.compile(r"(?:zeit|dauer|gesamtzeit|zubereitungszeit|time)\s*:?\s*(.{1,40})", re.I)
_QUANTITY_START = re.compile(r"^(?:[-*•–]\s*)?(?:\d|[½⅓⅔¼¾]|ein(?:e|en)?\s|etwas\s|n\.\s?b\.|prise\s|salz|pfeffer)", re.I)


def from_text(text):
    lines = [line.strip() for line in text.replace("\r", "\n").split("\n")]
    draft = RecipeDraft()
    section = None
    unsorted = []
    for line in lines:
        if not line:
            continue
        bare = line.rstrip(":").strip()
        heading = next((key for key, pattern in _HEADINGS.items() if pattern.match(bare) and len(bare) < 60), None)
        if heading:
            section = heading
            servings = _SERVINGS_TEXT.search(line)
            if servings and not draft.servings:
                draft.servings = int(servings.group(1))
            continue
        if not draft.name:
            draft.name = line
            continue
        if section is None:
            servings = _SERVINGS_TEXT.search(line)
            if servings and len(line) < 60 and not draft.servings:
                draft.servings = int(servings.group(1))
                continue
            timing = _TIME_TEXT.match(line)
            if timing and len(line) < 60 and minutes(timing.group(1)):
                draft.total_minutes = minutes(timing.group(1))
                continue
            unsorted.append(line)
        elif section == "ingredients":
            draft.ingredients.append(re.sub(r"^[-*•–]\s*", "", line))
        elif section == "steps":
            draft.steps.append(re.sub(r"^(?:\d{1,2}[.)]|[-*•–])\s*", "", line))
        else:
            draft.notes += line + "\n"
    if unsorted:
        if draft.ingredients or draft.steps:
            draft.notes = "\n".join(unsorted) + ("\n\n" + draft.notes if draft.notes else "")
        else:
            for line in unsorted:
                if _QUANTITY_START.match(line) and len(line) < 80 and not draft.steps:
                    draft.ingredients.append(re.sub(r"^[-*•–]\s*", "", line))
                else:
                    draft.steps.append(re.sub(r"^\d{1,2}[.)]\s*", "", line))
    return draft


# ---------------------------------------------------------------- dispatch


def _load_json(raw):
    try:
        return json.loads(raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw, strict=False)
    except (UnicodeDecodeError, ValueError) as error:
        raise ImportError_("Die JSON-Datei ist nicht lesbar.") from error


def _decode(raw):
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


_HOSTILE = (ValueError, TypeError, AttributeError, KeyError, IndexError, RecursionError, OverflowError,
            UnicodeError, EOFError, OSError, RuntimeError, NotImplementedError, zipfile.BadZipFile, zlib.error)


def read_text(text):
    """Parse pasted text and clean the drafts; any malformed input becomes ImportError_."""
    return _safely(lambda: parse_text(text))


def read_file(filename, raw):
    return _safely(lambda: parse_file(filename, raw))


def read_html(text):
    return _safely(lambda: from_html(text))


def _safely(parse):
    try:
        return finish(parse())
    except ImportError_:
        raise
    except _HOSTILE as error:
        raise ImportError_("Die Daten sind nicht lesbar oder haben ein unerwartetes Format.") from error


def parse_text(text, *, name=""):
    """Detect the format of pasted text or a text file."""
    if len(text) > MAX_TEXT_BYTES:
        raise ImportError_("Der Text ist zu lang.")
    stripped = text.lstrip()
    if stripped[:1] in "{[":
        try:
            data = json.loads(stripped, strict=False)
        except ValueError:
            data = None
        if data is not None:
            return from_json(data)
    if re.search(r"(?i)<script[^>]+application/ld\+json", text):
        return from_html(text)
    if is_meal_master(text):
        return from_meal_master(text)
    if is_cooklang(text):
        return [from_cooklang(text, name=name)]
    return [from_text(text)]


def _stem(filename):
    base = filename.replace("\\", "/").rsplit("/", 1)[-1]
    return base.rsplit(".", 1)[0] if "." in base else base


def parse_file(filename, raw, *, depth=0):
    lower = filename.lower()
    if raw[:4] == b"PK\x03\x04" or lower.endswith((".zip", ".paprikarecipes")):
        return _parse_zip(raw, depth=depth)
    if lower.endswith(".paprikarecipe"):
        return [_paprika_member(raw)]
    if raw[:2] == b"\x1f\x8b":
        if depth > 1:
            raise ImportError_("Die Datei ist mehrfach verschachtelt.")
        return parse_file(filename.removesuffix(".gz"), gunzip(raw), depth=depth + 1)
    if lower.endswith((".json", ".jsonld")):
        return from_json(_load_json(raw))
    if len(raw) > MAX_TEXT_BYTES and not lower.endswith((".html", ".htm")):
        raise ImportError_("Die Textdatei ist zu groß.")
    text = _decode(raw)
    if lower.endswith((".html", ".htm")):
        return from_html(text)
    if lower.endswith(".cook"):
        return [from_cooklang(text, name=_stem(filename))]
    return parse_text(text, name=_stem(filename))


def _parse_zip(raw, *, depth):
    if depth > 1:
        return []
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as error:
        raise ImportError_("Das ZIP-Archiv ist beschädigt.") from error
    infos = [info for info in archive.infolist() if not info.is_dir()]
    if len(infos) > MAX_ZIP_ENTRIES:
        raise ImportError_("Das Archiv enthält zu viele Dateien.")
    if sum(info.file_size for info in infos) > MAX_UNPACKED_BYTES:
        raise ImportError_("Das Archiv ist entpackt zu groß.")
    images = {}
    drafts = []
    with archive:
        for info in infos:
            name = info.filename
            lower = name.lower()
            if info.file_size > MAX_MEMBER_BYTES or "__macosx" in lower or lower.rsplit("/", 1)[-1].startswith("."):
                continue
            try:
                data = archive.read(info)
            except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError, zlib.error):
                continue
            folder = name.rsplit("/", 1)[0] if "/" in name else ""
            if lower.endswith((".jpg", ".jpeg", ".png", ".webp")):
                images.setdefault(folder, data)
                continue
            if lower.endswith((".json", ".paprikarecipe", ".cook", ".html", ".htm", ".mmf", ".mm", ".txt",
                               ".jsonld", ".zip", ".gz")):
                try:
                    found = parse_file(name, data, depth=depth + 1)
                except ImportError_:
                    continue
                for draft in found:
                    draft._folder = folder
                drafts.extend(found)
            if len(drafts) >= MAX_RECIPES:
                break
    for draft in drafts:
        folder = getattr(draft, "_folder", None)
        if draft.photo is not None or folder is None or (not folder and len(drafts) > 1):
            continue
        for image_folder, image in images.items():
            if image_folder == folder or (folder and image_folder.startswith(folder + "/")):
                draft.photo = image
                break
    return drafts


def finish(drafts):
    """Clean drafts, drop empty ones and enforce the recipe limit."""
    result = [draft.cleaned() for draft in drafts[:MAX_RECIPES]]
    return [draft for draft in result if not draft.is_empty]
