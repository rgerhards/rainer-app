import json
from dataclasses import dataclass

from django.db import transaction

from .services import gmail_source_id, import_assisted_receipt, register_ambiguous_gmail_sources

MAX_BYTES = 8 * 1024 * 1024


@dataclass
class BatchResult:
    imported: int = 0
    existing: int = 0
    review: int = 0

    def summary(self):
        return f"Neu: {self.imported}, bereits vorhanden: {self.existing}, zur Prüfung: {self.review}."


@transaction.atomic
def import_batch(owner, stream, *, verified_mailbox=False):
    raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Die Datei ist größer als 8 MiB.")
    try:
        batch = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("Ungültige JSON-Datei.") from exc
    if not isinstance(batch, dict) or batch.get("format") != "netto-chat-v1":
        raise ValueError("Erwartet wird eine Datei im Format netto-chat-v1.")
    rows = batch.get("belege")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 500:
        raise ValueError("Eine Datei darf 1 bis 500 Belege enthalten.")
    result = BatchResult()
    source_parts = {}
    for pos, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"Beleg {pos} ist unvollständig.")
        source, filename, text = (row.get(key) for key in ("message_id", "filename", "text"))
        if not all(isinstance(s, str) and s.strip() and "\0" not in s for s in (source, filename, text)):
            raise ValueError(f"Beleg {pos} benötigt Nachrichten-ID, Anhangnamen und Bontext.")
        if len(source) > 64 or len(filename) > 200 or len(text) > 100_000:
            raise ValueError(f"Beleg {pos} ist zu groß.")
        if not filename.startswith("Netto_Kassenbon_") or not filename.endswith(".pdf"):
            raise ValueError(f"Beleg {pos} hat keinen Netto-Anhangnamen.")
        try:
            for field in (source, filename, text):
                field.encode("utf-8")
        except UnicodeError as exc:
            raise ValueError(f"Beleg {pos} enthält ungültigen Text.") from exc
        part_id = row.get("part_id")
        if part_id is not None and (not isinstance(part_id, str) or not part_id.isascii()
                                    or not part_id.isprintable() or not 1 <= len(part_id) <= 120):
            raise ValueError(f"Beleg {pos} hat eine ungültige Gmail-MIME-Teilkennung.")
        parts = source_parts.setdefault((source, filename), set())
        if parts and (part_id is None or None in parts or part_id in parts):
            raise ValueError(f"Beleg {pos}: Gleichnamige Anhänge benötigen unterschiedliche MIME-Teilkennungen.")
        parts.add(part_id)
        if part_id is not None:
            register_ambiguous_gmail_sources(owner, [gmail_source_id(source, filename)])
        identity = gmail_source_id(source, filename, part_id)
        receipt, created = import_assisted_receipt(owner, filename, text, identity)
        if verified_mailbox:
            from .gmail import SENDER
            if row.get("gmail_from") != SENDER:
                raise ValueError(f"Beleg {pos}: Der geprüfte Gmail-Absender fehlt oder weicht ab.")
            if receipt.gmail_sender != SENDER:
                receipt.gmail_sender = SENDER
                receipt.save(update_fields=["gmail_sender"])
        result.imported += int(created)
        result.existing += int(not created)
        result.review += int(receipt.status == receipt.Status.REVIEW)
    return result


