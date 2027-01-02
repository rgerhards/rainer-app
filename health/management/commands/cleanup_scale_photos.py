from django.core.management.base import BaseCommand
from django.utils import timezone

from health.photos import cleanup


class Command(BaseCommand):
    help = "Abgelaufene Waagenfotos prüfen und mit --apply bereinigen."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        count = cleanup(timezone.now(), apply=options["apply"])
        self.stdout.write(f"{'Bereinigt' if options['apply'] else 'Abgelaufen'}: {count}")
