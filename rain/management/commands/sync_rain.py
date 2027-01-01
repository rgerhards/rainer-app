from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from rain.sync import SyncError, sync


class Command(BaseCommand):
    help = "Überträgt Regen und Schnee an die Annahmestelle der Wetterseite, sofern eingeschaltet."

    def add_arguments(self, parser):
        parser.add_argument("--retry", action="store_true",
                            help="Nach behobener Ursache auch abgewiesene Messungen und einen gesperrten Zugang erneut versuchen.")

    def handle(self, *args, **options):
        if not settings.RAIN_SYNC_ENABLED:
            self.stdout.write("Die Übertragung ist ausgeschaltet.")
            return
        owner = get_user_model().objects.filter(username=settings.RAIN_SYNC_USER, account__emergency=False).first()
        if owner is None:
            raise CommandError("Das Konto aus RAIN_SYNC_USER gibt es nicht.")
        try:
            rejected = sync(owner, retry=options["retry"])
        except SyncError as error:
            raise CommandError(str(error)) from None
        if rejected:
            raise CommandError(f"Abgelehnte Messungen: {rejected}. Sie stehen in der App unter Regen.")
        self.stdout.write("Alle Messungen sind übertragen.")
