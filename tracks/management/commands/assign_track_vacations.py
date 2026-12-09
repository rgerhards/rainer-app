from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from tracks.vacation_links import assign_vacations


class Command(BaseCommand):
    help = "Ordnet Tracks bei zeitlich eindeutiger Übereinstimmung vorläufig einer Reise zu."

    def add_arguments(self, parser):
        parser.add_argument("username", help="Konto für den Abgleich")
        parser.add_argument("--apply", action="store_true", help="Automatische Zuordnungen speichern")

    def handle(self, *args, **options):
        users = get_user_model().objects
        try:
            owner = users.get_by_natural_key(options["username"])
        except users.model.DoesNotExist as error:
            raise CommandError("Konto nicht gefunden.") from error

        counts = assign_vacations(owner, apply=options["apply"])
        mode = "Gespeichert" if options["apply"] else "Vorschau"
        self.stdout.write(
            f"{mode} · {counts['created']} neu · {counts['updated']} aktualisiert · "
            f"{counts['removed']} aufgehoben · {counts['unchanged']} unverändert · "
            f"{counts['manual']} manuell entschieden · {counts['ambiguous']} mit mehreren Treffern · "
            f"{counts['unmatched']} ohne passenden Zeitraum",
        )
