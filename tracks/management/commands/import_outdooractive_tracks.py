import sys
import tarfile

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from tracks.outdooractive import import_export, open_export


class Command(BaseCommand):
    help = "Prüft einen vollständigen Outdooractive-Export und importiert ihn auf Wunsch für ein persönliches Konto."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("source", help="Exportverzeichnis, TAR-Datei oder - für TAR auf Standardeingabe")
        parser.add_argument("--apply", action="store_true", help="Originale und Auswertungen speichern")

    def handle(self, *args, **options):
        owner = get_user_model().objects.filter(
            username=options["username"], is_active=True, account__emergency=False,
        ).first()
        if owner is None:
            raise CommandError("Aktives persönliches Zielkonto erforderlich.")
        try:
            with open_export(options["source"], sys.stdin.buffer if options["source"] == "-" else None) as export:
                new, unchanged, flagged, points, size, checksum = import_export(owner, *export, apply=options["apply"])
        except (OSError, tarfile.TarError) as error:
            raise CommandError("Der Export konnte nicht gelesen werden.") from error
        except ValueError as error:
            raise CommandError(str(error)) from error

        self.stdout.write("Import abgeschlossen." if options["apply"] else "Vorschau ohne Änderungen an der Datenbank.")
        self.stdout.write(
            f"{new + unchanged} GPX-Dateien, {size} Bytes, {points} GPS-Punkte, "
            f"{new} neu, {unchanged} vorhanden, {flagged} mit GPX-Prüfhinweisen. Manifest-SHA-256 {checksum}"
        )
