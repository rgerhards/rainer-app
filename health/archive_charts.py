import json
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from statistics import mean

from django.db import connection as database
from django.views.decorators.debug import sensitive_variables

from .archive_api import METRICS, archive_key, physical_time
from .google import Error, HealthError, data_cipher, decrypt
from .models import ArchiveMeasurement, ArchiveStream


CHART_PERIODS = (7, 30, 90)
SAMPLES_PER_DAY = 256
MAX_RECORDS_PER_DAY = 1024
COMPLETE_DAYS_PER_QUERY = 14
COMPLETE_RECORDS_PER_FETCH = 2048
AGGREGATION = {
    "daily": "Tagessumme von Google Health",
    "hourly": "Stundensumme von Google Health",
    "date": "Tageswert von Google Health",
    "sample": "Tagesmittel der Messwerte",
    "sleep": "Tagessumme der erfassten Schlafsitzungen",
    "exercise": "Tagessumme der erfassten Aktivitäten",
}


def metric_definitions(spec):
    metrics = METRICS[spec.key]
    if spec.mode == "exercise":
        return (("duration", "Sitzungsdauer", "min"), *metrics)
    return metrics


def chart_metrics(spec):
    return [(field, label) for field, label, _ in metric_definitions(spec)]


@sensitive_variables()
def dense_samples(stream, day_keys):
    # Rank within the (stream, day_key, id) index before fetching ciphertext.
    # Take the middle of each stride in archive order. Both the exact count and
    # selection see the same statement snapshot during an ongoing import.
    table = database.ops.quote_name(ArchiveMeasurement._meta.db_table)
    placeholders = ", ".join(["%s"] * len(day_keys))
    with database.cursor() as cursor:
        cursor.execute(
            f"""
            WITH ranked AS (
                SELECT id, day_key,
                       ROW_NUMBER() OVER (PARTITION BY day_key ORDER BY id) AS ordinal,
                       (COUNT(*) OVER (PARTITION BY day_key) + %s - 1) / %s AS stride
                FROM {table}
                WHERE stream_id = %s AND day_key IN ({placeholders})
            )
            SELECT ranked.day_key,
                   (SELECT encrypted_payload FROM {table} WHERE id = ranked.id),
                   ranked.stride > 1
            FROM ranked
            WHERE ((ranked.ordinal - 1 + ranked.stride / 2) %% ranked.stride) = 0
            ORDER BY ranked.day_key, ranked.ordinal
            """,
            [SAMPLES_PER_DAY, SAMPLES_PER_DAY, stream.pk, *day_keys],
        )
        return cursor.fetchall()


@sensitive_variables()
def complete_records(stream, day_keys):
    # Check each day via the archive index before reading its ciphertext. The
    # count and the payload read share a snapshot, even during a live import.
    table = database.ops.quote_name(ArchiveMeasurement._meta.db_table)
    for offset in range(0, len(day_keys), COMPLETE_DAYS_PER_QUERY):
        batch = day_keys[offset:offset + COMPLETE_DAYS_PER_QUERY]
        placeholders = ", ".join(["(%s)"] * len(batch))
        with database.cursor() as cursor:
            cursor.execute(
                f"""
                WITH requested(day_key) AS (VALUES {placeholders}),
                coverage AS (
                    SELECT requested.day_key, (
                        SELECT COUNT(*) FROM (
                            SELECT id FROM {table}
                            WHERE stream_id = %s AND day_key = requested.day_key
                            LIMIT %s
                        ) AS bounded_day
                    ) AS record_count
                    FROM requested
                )
                SELECT point.day_key AS archive_day, point.encrypted_payload, point.id AS record_id
                FROM coverage
                JOIN {table} AS point
                  ON point.stream_id = %s AND point.day_key = coverage.day_key
                WHERE coverage.record_count BETWEEN 1 AND %s
                UNION ALL
                SELECT NULL, NULL, NULL FROM coverage WHERE record_count > %s
                ORDER BY archive_day, record_id
                """,
                [*batch, stream.pk, MAX_RECORDS_PER_DAY + 1, stream.pk, MAX_RECORDS_PER_DAY, MAX_RECORDS_PER_DAY],
            )
            while rows := cursor.fetchmany(COMPLETE_RECORDS_PER_FETCH):
                yield from ((key, ciphertext) for key, ciphertext, _ in rows)


@sensitive_variables()
def sessions_without_overlap(sessions):
    # One representative per overlapping group keeps parallel records from
    # several devices or apps from inflating session totals.
    latest_end = None
    representative = None
    for start, end, day, metrics in sorted(sessions, key=lambda session: session[:2]):
        if representative is not None and start >= latest_end and start > representative[0]:
            yield representative[2:]
            representative = None
        if representative is None:
            representative = (start, end, day, metrics)
            latest_end = end
        else:
            latest_end = max(latest_end, end)
            previous_start, previous_end, _, previous_metrics = representative
            if (bool(metrics), end - start, len(metrics)) >= (
                bool(previous_metrics), previous_end - previous_start, len(previous_metrics)
            ):
                representative = (start, end, day, metrics)
    if representative is not None:
        yield representative[2:]


def seven_bucket_mean(values):
    averages = [None] * len(values)
    for index in range(6, len(values)):
        window = values[index - 6:index + 1]
        if all(value is not None for value in window):
            averages[index] = mean(window)
    return averages


@sensitive_variables()
def chart_buckets(stream, spec, day_keys, cipher):
    buckets = defaultdict(dict)
    samples = defaultdict(lambda: defaultdict(set))
    sessions = []
    sampled = limited = False
    if spec.mode == "sample":
        records = dense_samples(stream, list(day_keys))
    else:
        records = ((key, data, False) for key, data in complete_records(stream, list(day_keys)))

    for key, ciphertext, row_sampled in records:
        if key is None:
            limited = True
            continue
        sampled |= bool(row_sampled)
        payload = json.loads(decrypt(cipher, ciphertext))
        metrics = {field: Decimal(value) for field, value in payload["metrics"].items()}
        day = day_keys[key]
        if spec.mode == "sample":
            instant = physical_time(payload["time"]["physicalTime"])
            for field, value in metrics.items():
                samples[day, field][instant].add(value)
        elif spec.mode in {"sleep", "exercise"}:
            interval = payload["time"]
            start = physical_time(interval["startTime"])
            end = physical_time(interval["endTime"])
            if spec.mode == "exercise" and end > start:
                metrics["duration"] = Decimal(str((end - start).total_seconds())) / 60
            if metrics:
                sessions.append((start, end, day, metrics))
        else:
            label = day
            if spec.mode == "hourly":
                label = physical_time(payload["time"][0]).isoformat()
            buckets[label].update(metrics)

    for (day, field), instants in samples.items():
        buckets[day][field] = mean(mean(values) for values in instants.values())
    for day, metrics in sessions_without_overlap(sessions):
        for field, value in metrics.items():
            buckets[day][field] = buckets[day].get(field, Decimal(0)) + value
    return buckets, limited, sampled


@sensitive_variables()
def archive_chart(connection, spec, end_day, days):
    if days not in CHART_PERIODS:
        raise ValueError("Invalid archive chart period")
    start_day = end_day - timedelta(days=days - 1)
    dates = [start_day + timedelta(days=index) for index in range(days)]
    labels = [day.isoformat() for day in dates]
    hourly = spec.mode == "hourly"
    if hourly:
        beginning = datetime.combine(start_day, time.min, timezone.utc)
        labels = [(beginning + timedelta(hours=index)).isoformat() for index in range(days * 24)]

    buckets = defaultdict(dict)
    limited = sampled = False
    if connection is not None and connection.archive_authorized:
        stream = ArchiveStream.objects.filter(connection=connection, kind=spec.key).first()
        if stream is not None:
            cipher = data_cipher()
            if not connection.encrypted_archive_key:
                raise HealthError(Error.CONFIG)
            index_secret = decrypt(cipher, connection.encrypted_archive_key)
            day_keys = {archive_key(index_secret, "day", day.isoformat()): day.isoformat() for day in dates}
            buckets, limited, sampled = chart_buckets(stream, spec, day_keys, cipher)

    series = []
    for field, label, unit in metric_definitions(spec):
        divisor = 1_000_000 if unit == "km" else 1
        values = [buckets[stamp].get(field) for stamp in labels]
        values = [None if value is None else float(value / divisor) for value in values]
        series.append({
            "key": field,
            "label": label,
            "unit": unit,
            "aggregation": AGGREGATION[spec.mode],
            "values": values,
            "average": seven_bucket_mean(values),
        })
    return {
        "start": start_day.isoformat(),
        "end": end_day.isoformat(),
        "interval": "hour" if hourly else "day",
        "labels": labels,
        "series": series,
        "limited": limited,
        "sampled": sampled,
    }
