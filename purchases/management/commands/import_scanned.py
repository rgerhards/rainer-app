from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from purchases.parser import MAX_PDF_BYTES, MAX_TEXT_BYTES
from purchases.services import import_scanned_receipt


class Command(BaseCommand):
    help = "Importiert die geprüfte UTF-8-Transkription eines gescannten Kassenbons."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("datei", type=Path)
        parser.add_argument("--source-id", required=True, help="Feste Quellkennung dieses Scans.")
        parser.add_argument("--pdf", type=Path, help="Optionales Original des Scans als PDF.")

    def handle(self, *args, **options):
        owner = get_user_model().objects.filter(
            username=options["username"], is_active=True, account__emergency=False,
        ).first()
        if owner is None:
            raise CommandError("Aktives persönliches Zielkonto erforderlich.")

        transcription = options["datei"]
        pdf = options["pdf"]
        try:
            with transcription.open("rb") as stream:
                raw = stream.read(MAX_TEXT_BYTES)
            if len(raw) == MAX_TEXT_BYTES:
                raise CommandError("Die Transkription überschreitet das Textlimit.")
            text = raw.decode("utf-8-sig")
            data = None
            if pdf is not None:
                with pdf.open("rb") as stream:
                    data = stream.read(MAX_PDF_BYTES + 1)
            receipt, created = import_scanned_receipt(
                owner, (pdf or transcription).name, text, options["source_id"], data=data,
            )
        except (OSError, UnicodeError) as exc:
            raise CommandError("Transkription oder Scan-PDF konnte nicht gelesen werden.") from exc
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        action = "importiert" if created else "bereits vorhanden"
        self.stdout.write(f"Beleg {receipt.pk} {action}. {receipt.get_status_display()}.")
