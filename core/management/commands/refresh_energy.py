import time

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, close_old_connections
from django.utils import timezone

from core.electricity import refresh_electricity
from core.gas_storage import refresh_gas_storage

INTERVAL_SECONDS = 300


class Command(BaseCommand):
    help = "Refresh the stored German gas and electricity dashboard data."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true", help="Refresh every five minutes.")

    def handle(self, *args, **options):
        watch = options["watch"]
        while True:
            now = timezone.now()
            try:
                gas_available = refresh_gas_storage(now, force=not watch)
                electricity_updated = refresh_electricity(now)
            except DatabaseError:
                if not watch:
                    raise CommandError("Could not save the energy data.") from None
                self.stderr.write("Could not save the energy data. Will retry.")
            else:
                self.stdout.write(
                    f"Gas available: {gas_available}. Electricity datasets updated: {electricity_updated}."
                )
                if not watch:
                    return
            close_old_connections()
            time.sleep(INTERVAL_SECONDS)
