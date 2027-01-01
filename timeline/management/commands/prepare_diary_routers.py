"""Temporary second pass for the active diary routing trial."""
from datetime import timedelta
from time import monotonic

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db.models.functions import TruncDate
from django.utils import timezone

from core.modules import module_active
from timeline.history_priority import lower_priority
from timeline.location_rests import _bounds
from timeline.routing_comparison import compare_day, diary_router_enabled


class Command(BaseCommand):
    help = "Prepare both routers for the last ten local diary days of the configured trial account."

    def handle(self, *args, **options):
        if not settings.DIARY_ROUTER_USER:
            return
        owner = get_user_model().objects.filter(username=settings.DIARY_ROUTER_USER).first()
        if not owner or not module_active(owner, "timeline") or not diary_router_enabled(owner):
            raise CommandError("Routing trial account or routing service unavailable.")
        lower_priority()
        today = timezone.localdate()
        start = _bounds(today - timedelta(days=9))[0]
        end = _bounds(today)[1]
        points = apps.get_model("lunch", "LocationDiaryPoint")
        days = list(points.objects.filter(
            account__user=owner, recorded_at__gte=start, recorded_at__lt=end,
        ).annotate(day=TruncDate("recorded_at")).values_list("day", flat=True).order_by("-day").distinct())
        ready = pending = 0
        deadline = monotonic() + 480
        for day in days:
            if monotonic() >= deadline:
                break
            result = compare_day(owner, day, provider_seconds=18)
            if result and not result.get("walks_pending") and not any(p["pending"] for p in result["providers"].values()):
                ready += 1
            else:
                pending += 1
        self.stdout.write(f"days={len(days)} ready={ready} pending={pending} deferred={len(days)-ready-pending}")
