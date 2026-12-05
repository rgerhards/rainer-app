from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from health.sync import synchronize


class Command(BaseCommand):
    help = "Führt den Google-Health-Abruf für ein angegebenes Rainer-Konto fort."

    def add_arguments(self, parser):
        parser.add_argument("username", help="User-ID eines aktiven persönlichen Rainer-Kontos")
        parser.add_argument("--retry-blocked", action="store_true", help="Blockierte Archivfenster neu versuchen.")

    def handle(self, *args, **options):
        owner = get_user_model().objects.filter(
            username=options["username"], is_active=True, account__emergency=False,
        ).first()
        if owner is None:
            raise CommandError("Aktives persönliches Zielkonto erforderlich.")
        success, message = synchronize(owner, retry_blocked=options["retry_blocked"])
        if not success:
            raise CommandError(message)
        self.stdout.write(message)
