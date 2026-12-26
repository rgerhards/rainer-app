from django.core.management.base import BaseCommand
from django.utils import timezone

from water.retention import cleanup


class Command(BaseCommand):
    help = "Aufbewahrung von Wasserzählerfotos prüfen, nur mit --apply bereinigen."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        counts = cleanup(timezone.localdate(), apply=options["apply"])
        self.stdout.write(("Bereinigung" if options["apply"] else "Vorschau") + f" {dict(counts)}")
