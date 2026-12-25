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
            stored = DailyTemperature.objects.aggregate(first=Min("date"), last=Max("date"))
            first_reading = Reading.objects.aggregate(at=Min("measured_at"))["at"]
            if first_reading is None:
                self.stdout.write("Noch keine Ablesungen, nichts zu laden.")
                return
            start = timezone.localdate(first_reading)
            # Nach dem Import älterer Ablesungen fehlen auch die Temperaturen davor.
            if stored["first"] and stored["first"] <= start:
                start = stored["last"] - OVERLAP
        try:
            count = sync(start, timezone.localdate())
        except TemperatureError as error:
            raise CommandError(str(error)) from None
        self.stdout.write(f"{count} Tage gespeichert.")
