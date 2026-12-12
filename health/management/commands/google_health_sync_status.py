import json

from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone

from health.archive_api import STREAMS
from health.archive_sync import BLOCKED_ERRORS, archive_start, fresh_cutoff, fresh_target, refresh_due
from health.google import HealthError
from health.models import ArchiveStream, ExerciseRoute, GoogleHealthConnection
from health.sync import SYNC_LEASE


class Command(BaseCommand):
    help = "Gibt den gespeicherten Google-Health-Abrufstatus als JSON aus."

    def add_arguments(self, parser):
        parser.add_argument("username", help="User-ID eines aktiven persönlichen Rainer-Kontos")

    def handle(self, *args, **options):
        connection = GoogleHealthConnection.objects.filter(
            owner__username=options["username"], owner__is_active=True, owner__account__emergency=False,
        ).values(
            "id", "archive_authorized", "last_started_at", "last_succeeded_at", "last_error", "retry_at",
            "sync_id", "routes_authorized",
        ).first()
        if connection is None or not connection["archive_authorized"]:
            raise CommandError("Aktive Archivfreigabe für ein persönliches Zielkonto erforderlich.")
        try:
            start = archive_start()
        except HealthError as error:
            raise CommandError(str(error)) from None

        now = timezone.now()
        stored = {
            row["kind"]: row for row in ArchiveStream.objects.filter(
                connection_id=connection["id"], kind__in=STREAMS,
            ).values(
                "kind", "history_before", "fresh_until", "last_fresh_at", "window_start", "window_end",
                "window_backfill", "page_number", "last_error", "paused_backfill",
            )
        }
        streams = [stream_status(kind, stored.get(kind, {}), start, now) for kind in STREAMS]
        pending_routes = ExerciseRoute.objects.filter(
            measurement__stream__connection_id=connection["id"], pending=True,
        ) if connection["routes_authorized"] else ExerciseRoute.objects.none()
        remaining = pending_routes.count()
        self.stdout.write(json.dumps({
            "archive_start": start,
            "fresh_target_exclusive": fresh_target(now),
            "fresh_cutoff": fresh_cutoff(now),
            "as_of": now,
            "history_complete": not remaining and all(stream["history_complete"] for stream in streams),
            "routes_authorized": connection["routes_authorized"],
            "pending_routes": remaining,
            "failed_routes": pending_routes.exclude(last_error="").count(),
            "any_blocked": any(stream["blocked"] for stream in streams),
            "any_refresh_due": any(stream["refresh_due"] for stream in streams),
            "last_started_at": connection["last_started_at"],
            "last_succeeded_at": connection["last_succeeded_at"],
            "last_error": connection["last_error"],
            "retry_at": connection["retry_at"],
            "running": bool(
                connection["sync_id"] and connection["last_started_at"]
                and connection["last_started_at"] > now - SYNC_LEASE
            ),
            "streams": streams,
        }, cls=DjangoJSONEncoder))


def stream_status(kind, row, start, now):
    history_before = row.get("history_before")
    fresh_until = row.get("fresh_until")
    last_fresh_at = row.get("last_fresh_at")
    window_start = row.get("window_start")
    window_backfill = bool(window_start and row.get("window_backfill"))
    paused_backfill = row.get("paused_backfill", {})
    last_error = row.get("last_error", "")
    return {
        "kind": kind,
        "history_before": history_before,
        "fresh_until_exclusive": fresh_until,
        "last_fresh_at": last_fresh_at,
        "window_start": window_start,
        "window_end_exclusive": row.get("window_end"),
        "window_backfill": window_backfill,
        "window_pages_saved": row.get("page_number", 0),
        "paused_backfill": {
            key: paused_backfill[key] for key in ("start", "end", "page_number", "restarts", "error")
        } if paused_backfill else None,
        "last_error": last_error,
        "blocked": last_error in BLOCKED_ERRORS or paused_backfill.get("error") in BLOCKED_ERRORS,
        "history_complete": bool(
            fresh_until and history_before and history_before <= start and not window_backfill and not paused_backfill
        ),
        "refresh_due": refresh_due(fresh_until, last_fresh_at, now) or bool(window_start and not window_backfill),
    }
