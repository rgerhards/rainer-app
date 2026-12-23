"""Owner- and day-scoped versions for cached map geometry."""

import json
import os
from hashlib import sha256

from django.db import connections
from django.db.models import Case, CharField, Exists, Func, OuterRef, When
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from . import health_fallback
from .models import TimelinePoint, TimelineRecord
from .queries import DAY_MAP_KINDS, records_in_period


class _PostgresRowVersion(Func):
    arity = 1
    output_field = CharField()

    def as_postgresql(self, compiler, connection, **extra_context):
        # Include the tuple location for multiple updates in one transaction.
        alias = compiler.quote_name_unless_alias(self.source_expressions[0].alias)
        return f"({alias}.xmin::text || '/' || {alias}.ctid::text)", ()


@sensitive_variables()
def _digest(rows):
    return sha256(json.dumps(rows, default=str, separators=(",", ":")).encode()).hexdigest()


def google_version(owner, day):
    """Version the immutable source records that can supply this day's points."""
    records = TimelineRecord.objects.filter(owner=owner, kind__in=DAY_MAP_KINDS)
    records = records_in_period(records, day, day).filter(
        Exists(TimelinePoint.objects.filter(record_id=OuterRef("pk"))),
    ).order_by("pk")
    # Google import derives every point from the record content in the same
    # transaction. Importing another occurrence of a record leaves its map intact.
    fields = ["pk", "sha256"]
    if connections[records.db].vendor == "postgresql":
        records = records.annotate(row_version=_PostgresRowVersion("pk"))
        fields.append("row_version")
    return _digest(list(records.values_list(*fields)))


@sensitive_variables()
def health_version(owner, day):
    """Version the bounded set of available workouts using archive metadata."""
    first = max(health_fallback.FIRST_ROUTE_DAY, day - health_fallback.NEARBY_DAYS)
    last = min(timezone.localdate() + health_fallback.NEARBY_DAYS, day + health_fallback.NEARBY_DAYS)
    if first > last:
        return None
    source = health_fallback._route_source(owner)
    if source is None:
        return None
    routes, _, archive_key = source
    keys = [key for _, key in health_fallback._keyed_days(first, last, archive_key)]
    priority = Case(*(When(measurement__day_key=key, then=index) for index, key in enumerate(keys)))
    routes = routes.filter(measurement__day_key__in=keys).order_by(priority, "-pk")
    fields = ["pk", "measurement__day_key", "measurement__stream__connection__routes_authorized"]
    if connections[routes.db].vendor == "postgresql":
        # Summary upserts and TCX replacement can both retain their existing
        # application IDs and revisions. PostgreSQL versions each updated row.
        routes = routes.annotate(
            route_version=_PostgresRowVersion("pk"),
            summary_version=_PostgresRowVersion("measurement__day_key"),
        )
        fields.extend(("route_version", "summary_version"))
    else:
        # SQLite is used for local development. The sync updates this timestamp
        # atomically with summary upserts, and sets file_revision on download.
        fields.extend(("revision", "file_revision", "measurement__stream__last_attempted_at"))
    rows = list(routes.values_list(*fields)[:health_fallback.ROUTE_LIMIT + 1])
    if not rows:
        return None
    # A configured key can be removed while the archive index key and some
    # workout rows remain readable with another configured key.
    return _digest((rows, timezone.get_current_timezone_name(), os.getenv("GOOGLE_HEALTH_FERNET_KEYS")))
