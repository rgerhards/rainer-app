"""Recipe helpers: scaling ingredient quantities and schema.org export."""

import re
from dataclasses import dataclass
from fractions import Fraction

MAX_SERVINGS = 99

_FRACTION_CHARS = {
    "½": Fraction(1, 2), "⅓": Fraction(1, 3), "⅔": Fraction(2, 3), "¼": Fraction(1, 4),
    "¾": Fraction(3, 4), "⅕": Fraction(1, 5), "⅙": Fraction(1, 6), "⅛": Fraction(1, 8),
}
_NICE_FRACTIONS = [
    (Fraction(1, 4), "¼"), (Fraction(1, 3), "⅓"), (Fraction(1, 2), "½"),
    (Fraction(2, 3), "⅔"), (Fraction(3, 4), "¾"),
]
_MIXED = r"\d{1,4}\s+\d{1,3}\s*/\s*\d{1,3}"
_SLASH = r"\d{1,4}\s*/\s*\d{1,4}"
_THOUSANDS = r"\d{1,3}(?:\.\d{3})+(?![\d,])"
_DECIMAL = r"\d{1,5}(?:[.,]\d{1,3})?(?:\s*[½⅓⅔¼¾⅕⅙⅛])?"
_NUMBER = rf"(?:{_MIXED}|{_SLASH}|{_THOUSANDS}|{_DECIMAL}|[½⅓⅔¼¾⅕⅙⅛])"
_QUANTITY = re.compile(rf"^(?P<first>{_NUMBER})(?:\s*(?:-|–|bis)\s*(?P<second>{_NUMBER}))?(?=\s|[^\d\s.,/]|$)")


@dataclass(frozen=True)
class Ingredient:
    text: str
    quantity: str = ""
    rest: str = ""

    @property
    def scaled(self):
        return bool(self.quantity)


def _parse_number(text):
    mixed = re.fullmatch(r"(\d+)\s+(\d+)\s*/\s*(\d+)", text)
    if mixed:
        whole, numerator, denominator = (int(part) for part in mixed.groups())
        if denominator == 0:
            raise ValueError("division by zero")
        return whole + Fraction(numerator, denominator)
    if re.fullmatch(_THOUSANDS, text):
        return Fraction(int(text.replace(".", "")))
    text = "".join(text.split())
    if "/" in text:
        numerator, denominator = text.split("/")
        if int(denominator) == 0:
            raise ValueError("division by zero")
        return Fraction(int(numerator), int(denominator))
    value = Fraction(0)
    if text and text[-1] in _FRACTION_CHARS:
        value += _FRACTION_CHARS[text[-1]]
        text = text[:-1]
    if text:
        value += Fraction(text.replace(",", "."))
    return value


def format_quantity(value):
    """Format a scaled amount the way a German recipe would write it."""
    if value <= 0:
        return "0"
    if value < Fraction(1, 8):
        return f"{float(value):.2f}".replace(".", ",")
    if value >= 10:
        return str(round(value))
    whole = int(value)
    rest = value - whole
    for fraction, symbol in _NICE_FRACTIONS:
        if abs(rest - fraction) < Fraction(1, 24):
            return f"{whole} {symbol}" if whole else symbol
    if rest < Fraction(1, 24):
        return str(whole)
    if rest > Fraction(23, 24):
        return str(whole + 1)
    return f"{float(value):.1f}".replace(".", ",")


def scale_ingredient(line, factor):
    match = _QUANTITY.match(line)
    if not match:
        return Ingredient(line)
    try:
        amounts = [_parse_number(match["first"])]
        if match["second"]:
            amounts.append(_parse_number(match["second"]))
    except (ValueError, ZeroDivisionError):
        return Ingredient(line)
    quantity = "–".join(format_quantity(amount * factor) for amount in amounts)
    return Ingredient(line, quantity, line[match.end():].lstrip())


def scaled_ingredients(lines, servings, wanted):
    if not servings or not wanted or servings == wanted:
        return [Ingredient(line) for line in lines]
    factor = Fraction(wanted, servings)
    return [scale_ingredient(line, factor) for line in lines]


def wanted_servings(dish, value):
    if not dish.servings:
        return None
    try:
        wanted = int(value)
    except (TypeError, ValueError):
        return dish.servings
    return min(max(wanted, 1), MAX_SERVINGS)


def schema_org(dish):
    """Return the dish as a schema.org Recipe (JSON-LD), the common exchange format."""
    data = {
        "@context": "https://schema.org",
        "@type": "Recipe",
        "name": dish.name,
    }
    if dish.servings:
        data["recipeYield"] = f"{dish.servings} Portionen"
    if dish.total_minutes:
        data["totalTime"] = f"PT{dish.total_minutes}M"
    if dish.ingredient_lines:
        data["recipeIngredient"] = dish.ingredient_lines
    if dish.step_lines:
        data["recipeInstructions"] = [{"@type": "HowToStep", "text": step} for step in dish.step_lines]
    tags = [tag.name for tag in dish.tags.all()]
    if tags:
        data["keywords"] = ", ".join(tags)
    if dish.recipe.strip():
        data["description"] = dish.recipe.strip()
    if dish.source_url:
        data["url"] = dish.source_url
    elif dish.source.strip():
        data["isBasedOn"] = dish.source.strip()
    return data
