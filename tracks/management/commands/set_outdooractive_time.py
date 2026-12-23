"""Store the verified output of tools/outdooractive_time.py."""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from tracks.gpx import analyze
from tracks.models import Track


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("source_id")
        parser.add_argument("source_sha256")
        parser.add_argument("seconds", type=int)
        parser.add_argument("--apply", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        track = Track.objects.select_for_update().filter(
            owner__username=options["username"], source_id=options["source_id"],
            source_sha256=options["source_sha256"],
        ).only("moving_time_s", "duration_s").first()
        if track is None:
            raise CommandError("Kein passender GPX-Track für dieses Konto.")
        seconds = options["seconds"]
        duration = track.duration_s
        marker = getattr(track, "end_marker", None)
        if marker and marker.end_index is not None:
            duration = analyze(bytes(track.original_gpx))["duration_s"]
        if duration is None or not 0 <= seconds <= duration:
            raise CommandError("Bewegungszeit außerhalb der Zeitspanne.")
        if track.moving_time_s is not None:
            if track.moving_time_s != seconds:
                raise CommandError("Abweichende Bewegungszeit bereits hinterlegt.")
            return "Unverändert"
        if not options["apply"]:
            return "Vorschau ohne Änderung"
        track.moving_time_s = seconds
        track.save(update_fields=["moving_time_s"])
        return "Bewegungszeit gespeichert"
