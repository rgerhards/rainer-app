"""Holt fehlende Tagesmitteltemperaturen aus der Wetter-API."""
from datetime import date, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Max, Min
from django.utils import timezone

from water.models import DailyTemperature, Reading
from water.temperatures import TemperatureError, sync

OVERLAP = timedelta(days=7)


class Command(BaseCommand):
    help = "Holt Tagesmitteltemperaturen seit dem letzten gespeicherten Tag, anfangs ab der ersten Wasserablesung."

    def add_arguments(self, parser):
        parser.add_argument("--from", dest="start", type=date.fromisoformat, help="Ab diesem Tag laden (JJJJ-MM-TT).")

    def handle(self, *args, **options):
        start = options["start"]
        if start is None:
            latest = DailyTemperature.objects.aggregate(day=Max("date"))["day"]
            first = Reading.objects.aggregate(at=Min("measured_at"))["at"]
            if latest:
                start = latest - OVERLAP
            elif first:
                start = timezone.localdate(first)
            else:
                self.stdout.write("Noch keine Ablesungen, nichts zu laden.")
                return
        try:
            count = sync(start, timezone.localdate())
        except TemperatureError as error:
            raise CommandError(str(error)) from None
        self.stdout.write(f"{count} Tage gespeichert.")
