import re
from html.parser import HTMLParser


_BALANCE = re.compile(
    r"\bdein\s*°?\s*punktestand\s*beträgt\s*jetzt\s*:?\s*"
    r"([0-9]{1,3}(?:[.\s][0-9]{3})+|[0-9]+)\s*(?:°\s*p(?:unkte)?|punkte)\b",
    re.IGNORECASE,
)
_TEXT_BOUNDARIES = {
    "br", "div", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "li",
    "p", "table", "tbody", "td", "tfoot", "th", "thead", "tr",
}
_NON_CONTENT = {"head", "script", "style", "template"}


class _EmailText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self._ignored_tags = []

    def handle_starttag(self, tag, attrs):
        if tag in _NON_CONTENT:
            self._ignored_tags.append(tag)
        elif tag in _TEXT_BOUNDARIES:
            self.handle_data(" ")

    def handle_endtag(self, tag):
        if self._ignored_tags and tag == self._ignored_tags[-1]:
            self._ignored_tags.pop()
        elif tag in _TEXT_BOUNDARIES:
            self.handle_data(" ")

    def handle_data(self, data):
        if not self._ignored_tags:
            self.parts.append(data)


def parse_balance(html: str) -> int | None:
    """Read the final point balance from a PAYBACK purchase notification."""
    parser = _EmailText()
    parser.feed(html)
    parser.close()
    content = " ".join("".join(parser.parts).split())
    try:
        balances = {
            int(re.sub(r"[.\s]", "", match.group(1)))
            for match in _BALANCE.finditer(content)
        }
    except ValueError:
        return None
    return balances.pop() if len(balances) == 1 else None
