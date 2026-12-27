from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from health.archive_sync import fresh_checkpoint
from health.sync import synchronize
from core.modules import module_active


class Command(BaseCommand):
    help = "Führt den Google-Health-Abruf für ein angegebenes Rainer-Konto fort."

    def add_arguments(self, parser):
        parser.add_argument("username", help="User-ID eines aktiven persönlichen Rainer-Kontos")
        parser.add_argument("--retry-blocked", action="store_true", help="Blockierte Archivfenster neu versuchen.")
        parser.add_argument("--archive-only", action="store_true", help="Eine bestehende Archivfreigabe voraussetzen.")
        parser.add_argument(
            "--scheduled", action="store_true",
            help="Nur das Archiv abrufen und bei frischem Teilfortschritt einmal unmittelbar fortsetzen.",
        )

    def handle(self, *args, **options):
        owner = get_user_model().objects.filter(
            username=options["username"], is_active=True, account__emergency=False,
        ).first()
        if owner is None:
            raise CommandError("Aktives persönliches Zielkonto erforderlich.")
        scheduled = options["scheduled"]
        if not module_active(owner, "health"):
            self.stdout.write("Gesundheit ist für dieses Konto deaktiviert.")
            return
        checkpoint = fresh_checkpoint(owner) if scheduled else None
        attempts = 2 if scheduled else 1
        for _ in range(attempts):
            success, message = synchronize(
                owner, retry_blocked=options["retry_blocked"], archive_only=scheduled or options["archive_only"],
            )
            if not success:
                raise CommandError(message)
            if not checkpoint:
                break
            current = fresh_checkpoint(owner)
            if not current or checkpoint == current:
                break
            checkpoint = current
        self.stdout.write(message)
