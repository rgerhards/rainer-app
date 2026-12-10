from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from vacations.world_map import map_for_owner


class Command(BaseCommand):
    help = "Erzeugt oder aktualisiert die private Urlaubsweltkarte eines Kontos."

    def add_arguments(self, parser):
        parser.add_argument("username")

    def handle(self, *args, **options):
        users = get_user_model().objects
        try:
            owner = users.get_by_natural_key(options["username"])
        except users.model.DoesNotExist as error:
            raise CommandError("Konto nicht gefunden.") from error
        snapshot = map_for_owner(owner)
        if snapshot is None or not snapshot.trip_count:
            self.stdout.write("Keine Reisen für die Weltkarte vorhanden.")
            return
        self.stdout.write(
            f"{snapshot.manual_count + snapshot.track_count}/{snapshot.trip_count} Reisen mit Ortsbeleg: "
            f"{snapshot.manual_count} manuell, {snapshot.track_count} aus Tracks."
        )
