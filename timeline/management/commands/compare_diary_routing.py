from datetime import date, timedelta
import json

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse
from django.views.decorators.debug import sensitive_variables

from timeline.forms import FIRST_MAP_DAY, LAST_MAP_DAY
from timeline.routing_comparison import compare_day, difference_rank, routing_bases


class Command(BaseCommand):
    help = "Compute OSRM and Valhalla diary routes for an account and report differences without coordinates."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--start", required=True, type=date.fromisoformat)
        parser.add_argument("--end", required=True, type=date.fromisoformat)
        parser.add_argument("--refresh", action="store_true", help="Calculate even if the cached comparison is current.")

    @sensitive_variables()
    def handle(self, *args, **options):
        if not routing_bases():
            raise CommandError("Both routing services and the location diary must be configured.")
        start, end = options["start"], options["end"]
        if not FIRST_MAP_DAY <= start <= end <= LAST_MAP_DAY:
            raise CommandError("Invalid date range.")
        users = get_user_model()._default_manager
        try:
            owner = users.get_by_natural_key(options["username"])
        except get_user_model().DoesNotExist:
            raise CommandError("The specified account does not exist.") from None
        overview = reverse("timeline:overview")
        daily = []
        differences = []
        day = start
        while day <= end:
            day_iso = day.isoformat()
            result = compare_day(owner, day, refresh=options["refresh"])
            if result is None:
                daily.append({"day": day_iso, "status": "no_diary"})
            else:
                providers = {
                    name: {key: value for key, value in provider.items() if key != "lines"}
                    for name, provider in result["providers"].items()
                }
                status = "pending" if any(p["pending"] for p in providers.values()) else "ready"
                url = f"{overview}?tag={day_iso}&vergleich=1"
                daily.append({
                    "day": day_iso, "url": url, "status": status, "limited": result["limited"], "providers": providers,
                })
                differences.extend({"day": day_iso, "url": url, **row} for row in result["differences"])
            if options["verbosity"] >= 1:
                self.stderr.write(f"{day_iso} {daily[-1]['status']}")
            day += timedelta(days=1)
        differences.sort(key=difference_rank, reverse=True)
        self.stdout.write(json.dumps({
            "start": start.isoformat(), "end": end.isoformat(), "days": daily,
            "largest_geometry_differences": [row for row in differences if row["availability"] == "both"][:10],
            "largest_osrm_only": [row for row in differences if row["availability"] == "osrm_only"][:10],
            "largest_valhalla_only": [row for row in differences if row["availability"] == "valhalla_only"][:10],
        }, ensure_ascii=False))
