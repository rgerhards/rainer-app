from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from purchases.gmail import GmailImportError, connect_mailbox, sync_mailbox
from purchases.models import GmailConnection
from core.modules import module_active


class Command(BaseCommand):
    help = "Verbindet ein Gmail-Postfach oder ruft Netto-Kassenbons mit Lesezugriff ab."

    def add_arguments(self, parser):
        parser.add_argument("--owner", required=True, help="User-ID des persönlichen App-Kontos")
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--connect", metavar="CLIENT_JSON", help="Google-OAuth-Desktopclient einrichten")
        mode.add_argument("--disconnect", action="store_true", help="Lokale Gmail-Autorisierung entfernen")
        mode.add_argument("--full", action="store_true", help="Die gesamte Historie durchsuchen")

    def handle(self, *args, **options):
        user_model = get_user_model()
        try:
            owner = user_model.objects.get_by_natural_key(options["owner"])
        except user_model.DoesNotExist as exc:
            raise CommandError("Das App-Konto wurde nicht gefunden.") from exc
        if not owner.is_active or getattr(getattr(owner, "account", None), "emergency", False):
            raise CommandError("Ein aktives persönliches App-Konto ist erforderlich.")

        if not options["disconnect"] and not module_active(owner, "purchases"):
            self.stdout.write("Einkäufe sind für dieses Konto deaktiviert.")
            return
        try:
            if options["connect"]:
                connect_mailbox(owner, options["connect"])
                self.stdout.write("Gmail-Lesezugriff eingerichtet.")
                return
            connection = GmailConnection.objects.get(owner=owner)
            if options["disconnect"]:
                connection.delete()
                self.stdout.write("Lokale Autorisierung entfernt. Der Widerruf ist im Google-Konto möglich.")
                return
            imported, rejected = sync_mailbox(connection, full=options["full"])
        except GmailConnection.DoesNotExist as exc:
            raise CommandError("Für dieses App-Konto ist kein Gmail-Postfach verbunden.") from exc
        except GmailImportError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"Abruf abgeschlossen. Neue Belege: {imported}. Abgewiesene Anhänge: {rejected}.")
