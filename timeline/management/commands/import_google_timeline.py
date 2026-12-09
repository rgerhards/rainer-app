import json
from pathlib import Path
import re
import sys

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from timeline.import_google import import_google_timeline


class Command(BaseCommand):
    help = "Prüft einen Google-Maps-Zeitachsenexport und übernimmt ihn auf Wunsch in ein persönliches Konto."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("source", help="JSON-Datei oder - für die Standardeingabe")
        parser.add_argument("--apply", metavar="SHA256", help="Übernimmt genau die geprüfte Quelldatei")

    def handle(self, *args, **options):
        users = get_user_model()
        owner = users.objects.filter(
            username=options["username"], is_active=True, account__emergency=False,
        ).first()
        if owner is None:
            raise CommandError("Aktives persönliches Zielkonto erforderlich.")
        expected = options["apply"]
        if expected is not None and not re.fullmatch(r"[a-fA-F0-9]{64}", expected):
            raise CommandError("Für --apply ist die SHA-256-Prüfsumme aus der Vorschau erforderlich.")
        target = options["source"]
        expected = expected.lower() if expected is not None else None

        def progress(processed):
            self.stderr.write(f"{processed} Quellpositionen verarbeitet.")

        report_options = {"expected_sha256": expected, "progress": progress}
        try:
            if target == "-":
                report = import_google_timeline(owner, sys.stdin.buffer, **report_options)
            else:
                with Path(target).open("rb") as source:
                    report = import_google_timeline(owner, source, **report_options)
        except OSError as error:
            raise CommandError("Exportdatei konnte nicht gelesen werden.") from error
        except users.DoesNotExist as error:
            raise CommandError("Aktives persönliches Zielkonto erforderlich.") from error
        except DatabaseError:
            raise CommandError("Zeitachsen-Datenbankzugriff fehlgeschlagen.") from None
        except ValueError as error:
            raise CommandError(str(error)) from error
        self.stdout.write(json.dumps(report, indent=2))
