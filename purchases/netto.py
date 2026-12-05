import re
from itertools import chain, islice


_EBON = re.compile(r"^\*{3}\s*ebon\s*\*{3}\s*", re.I)
_NETTO = re.compile(r"NETTO(?:\s+Filiale\s+[0-9]+)?", re.I)
_LEGAL_NAME = re.compile(r"Netto Marken-Discount(?:\s+Stiftung\s*&\s*Co\.\s*KG)?", re.I)
_WEBSITE = "www.netto-online.de"
_HEADER_END = re.compile(r"EUR|SUMME\b.*|.+\s-?[0-9.]+,[0-9]{2}[*-]?(?:\s+[A-Z])?", re.I)
_GMAIL_EXTRACT_NOTICE = (
    "The inline attachment extraction is incomplete. Use extraction_file_uri for the complete "
    "content and images as JSON, or file_uri for the original attachment."
)
_FIRST_EXTRACTED_PAGE = re.compile(r"<PARSED TEXT FOR PAGE: 1 / [1-9][0-9]*>")


def has_netto_header_v1(text):
    """Identify Netto Marken-Discount from the issuer block. Used by migration 0004."""
    header = []
    nonempty = (line.strip() for line in text.splitlines() if line.strip())
    first = next(nonempty, "")
    if first == _GMAIL_EXTRACT_NOTICE:
        first = next(nonempty, "")
        if not _FIRST_EXTRACTED_PAGE.fullmatch(first):
            return False
    if _FIRST_EXTRACTED_PAGE.fullmatch(first):
        first = next(nonempty, "")
    for line in islice(chain((first,), nonempty), 12):
        if _HEADER_END.fullmatch(line):
            break
        line = " ".join(line.split())
        if not header:
            line = _EBON.sub("", line)
        if line:
            header.append(line)
    if not header:
        return False
    name = header[0]
    if _LEGAL_NAME.fullmatch(name):
        return True
    if name.casefold().endswith(" " + _WEBSITE):
        return bool(_NETTO.fullmatch(name[: -(len(_WEBSITE) + 1)]))
    return bool(_NETTO.fullmatch(name)) and any(line.casefold() == _WEBSITE for line in header[1:])
