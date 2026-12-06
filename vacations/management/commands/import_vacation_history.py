import sys
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from vacations.import_history import MAX_SOURCE_BYTES, read_history, store_history


class Command(BaseCommand):
    help = "Prüft eine UTF-8-Urlaubschronik und importiert sie auf Wunsch als persönliche Prüfvorschläge."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("source", help="UTF-8-Datei oder - für Standardeingabe")
        parser.add_argument("--title", default="Urlaubschronik")
        parser.add_argument("--apply", action="store_true", help="Originalquelle und Prüfvorschläge speichern")

    def handle(self, *args, **options):
        owner = get_user_model().objects.filter(
            username=options["username"], is_active=True, account__emergency=False,
        ).first()
        if owner is None:
            raise CommandError("Aktives persönliches Zielkonto erforderlich.")
        title = options["title"].strip()
        if not title or len(title) > 180 or "\x00" in title:
            raise CommandError("Quellentitel mit 1 bis 180 Zeichen erforderlich.")

        try:
            if options["source"] == "-":
                raw = sys.stdin.buffer.read(MAX_SOURCE_BYTES + 1)
            else:
                with Path(options["source"]).open("rb") as stream:
                    raw = stream.read(MAX_SOURCE_BYTES + 1)
            text, checksum, entries = read_history(raw)
        except OSError as exc:
            raise CommandError("Quelldatei konnte nicht gelesen werden.") from exc
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        if options["apply"]:
            created = store_history(owner, title, text, checksum, entries)
            self.stdout.write("Quelle gespeichert." if created else "Diese Quelle ist bereits vollständig gespeichert.")
        else:
            self.stdout.write("Vorschau ohne Änderungen an der Datenbank.")
        covered = sum(entry.last_line - entry.first_line + 1 for entry in entries)
        flagged = sum(bool(entry.import_note) for entry in entries)
        self.stdout.write(
            f"{len(raw)} Bytes, {covered}/{len(text.splitlines())} Quellzeilen, "
            f"{len(entries)} Vorschläge, davon {flagged} mit Prüfhinweis. SHA-256 {checksum}"
        )
