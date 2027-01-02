import time

from django.apps import apps
from django.conf import settings
from django.core.management import call_command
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
        last_cleanup = None
        last_scale_cleanup = None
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
            if watch and apps.is_installed("tasks"):
                from tasks.voice_debug import purge
                try:
                    purge()
                except DatabaseError:
                    self.stderr.write("Voice diagnostic cleanup failed. Will retry.")
            if watch and apps.is_installed("water"):
                today = timezone.localdate()
                if last_cleanup != today:
                    from water.retention import cleanup
                    try:
                        counts = cleanup(today, apply=True)
                    except DatabaseError:
                        self.stderr.write("Water photo cleanup failed. Will retry.")
                    else:
                        self.stdout.write(f"Water photo retention {dict(counts)}")
                        last_cleanup = today
            if watch and apps.is_installed("health"):
                today = timezone.localdate(now)
                if last_scale_cleanup != today:
                    from health.photos import cleanup

                    try:
                        count = cleanup(now, apply=True)
                    except DatabaseError:
                        self.stderr.write("Scale photo cleanup failed. Will retry.")
                    else:
                        self.stdout.write(f"Expired scale photos cleared: {count}")
                        last_scale_cleanup = today
            if watch and settings.RAIN_SYNC_ENABLED and apps.is_installed("rain"):
                try:
                    call_command("sync_rain", stdout=self.stdout)
                except (CommandError, DatabaseError) as error:
                    # Offene Messungen bleiben gespeichert und gehen beim nächsten Durchlauf mit.
                    self.stderr.write(f"Rain sync: {error if isinstance(error, CommandError) else 'database error'}")
            close_old_connections()
            time.sleep(INTERVAL_SECONDS)
