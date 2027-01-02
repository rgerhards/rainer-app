from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from purchases.assisted import import_batch


class Command(BaseCommand):
    help = "Liest aus Gmail extrahierte Netto-Bontexte (netto-chat-v1) und PAYBACK-Punktestände (payback-chat-v1)."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("datei", type=Path)
        parser.add_argument("--gmail-verified", action="store_true",
                            help="Für Netto wurde der Absender jeder Nachrichten-ID direkt in Gmail geprüft.")

    def handle(self, *args, **options):
        owner = get_user_model().objects.filter(username=options["username"], is_active=True,
                                                account__emergency=False).first()
        if owner is None:
            raise CommandError("Aktives persönliches Zielkonto erforderlich.")
        try:
            with options["datei"].open("rb") as stream:
                result = import_batch(owner, stream, verified_mailbox=options["gmail_verified"])
        except (OSError, ValueError) as exc:
            raise CommandError("Import abgebrochen. " + str(exc)) from exc
        self.stdout.write(result.summary())
