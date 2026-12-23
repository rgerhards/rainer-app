"""Load privately maintained hike descriptions without importing tentative matches."""
import json
import sys

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from tracks.models import Hike, Track


class Command(BaseCommand):
    help = "Wanderungen aus einer privaten JSON-Datei über stdin anlegen."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--apply", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        tracks = Track.objects.select_for_update().filter(owner__username=options["username"])
        try:
            for entry in json.load(sys.stdin)["wanderungen"]:
                ref = entry["standardtrack"]
                track = tracks.only("owner_id").get(pk=ref["track_id"], source_id=ref["outdooractive_id"])
                hike, created = Hike.objects.get_or_create(
                    owner_id=track.owner_id, standard_track=track,
                    defaults={"name": entry["name"], "description": entry.get("beschreibung", ""),
                              "variants": entry.get("varianten", ""), "memories": entry.get("erinnerungen", "")},
                )
                if created:
                    hike.full_clean()
                    hike.visits.create(track=track, confirmed=True, notes=entry.get("hinweis_zum_standardtrack", ""))
                self.stdout.write(f"Track {track.pk}: " + ("neu" if created else "vorhanden"))
        except (KeyError, TypeError, ValueError, Track.DoesNotExist) as exc:
            raise CommandError("Datei oder Standardtrack passt nicht zum Konto.") from exc
        if not options["apply"]:
            transaction.set_rollback(True)
            self.stdout.write("Probelauf ohne Speicherung.")
