import json
import time
from dataclasses import dataclass
from datetime import date, timedelta, timezone
from decimal import Decimal, InvalidOperation

from django.utils.crypto import salted_hmac
from django.utils.dateparse import parse_datetime
from django.views.decorators.debug import sensitive_variables

from .google import TIMEOUT, Error, HealthError, get_json, parse_weight


@dataclass(frozen=True)
class Stream:
    key: str
    data_type: str
    field: str
    label: str
    mode: str
    days: int = 28


STREAMS = {
    stream.key: stream for stream in (
        Stream("weight", "weight", "weight", "Gewicht", "sample", 84),
        Stream("sleep", "sleep", "sleep", "Schlafsitzungen", "sleep"),
        Stream("steps-day", "steps", "steps", "Schritte pro Tag", "daily", 84),
        Stream("steps-hour", "steps", "steps", "Schritte pro Stunde", "hourly"),
        Stream("heart-rate", "heart-rate", "heartRate", "Herzfrequenz", "sample", 3),
        Stream("resting-heart-rate", "daily-resting-heart-rate", "dailyRestingHeartRate", "Ruhepuls", "date", 84),
        Stream("exercise", "exercise", "exercise", "Aktivitäten und Sport", "exercise"),
        Stream("distance", "distance", "distance", "Strecke pro Tag", "daily", 84),
        Stream("hrv", "heart-rate-variability", "heartRateVariability", "HRV-Messungen", "sample", 14),
        Stream("hrv-day", "daily-heart-rate-variability", "dailyHeartRateVariability", "HRV pro Tag", "date", 84),
        Stream("vo2-max", "vo2-max", "vo2Max", "VO₂max-Messungen", "sample", 84),
        Stream("vo2-max-day", "daily-vo2-max", "dailyVo2Max", "VO₂max pro Tag", "date", 84),
        Stream("vo2-max-run", "run-vo2-max", "runVo2Max", "VO₂max beim Laufen", "sample", 84),
    )
}


def civil_day(day):
    return {"date": {"year": day.year, "month": day.month, "day": day.day}, "time": {}}


def utc_boundary(day):
    return f"{day.isoformat()}T00:00:00Z"


@sensitive_variables()
def request_page(session, token, google_id, spec, start, end, page_token, deadline):
    resource = f"users/{google_id}/dataTypes/{spec.data_type}/dataPoints"
    arguments = {"pageSize": 1000}
    if page_token:
        arguments["pageToken"] = page_token
    if spec.mode == "daily":
        resource += ":dailyRollUp"
        arguments.update(
            range={"start": civil_day(start), "end": civil_day(end)}, windowSizeDays=1, pageSize=spec.days,
        )
    elif spec.mode == "hourly":
        resource += ":rollUp"
        arguments.update(range={"startTime": utc_boundary(start), "endTime": utc_boundary(end)}, windowSize="3600s")
    else:
        fields = {
            "sample": ("sample_time.physical_time", utc_boundary),
            "date": ("date", date.isoformat),
            "sleep": ("interval.civil_end_time", date.isoformat),
            "exercise": ("interval.civil_start_time", date.isoformat),
        }
        field, literal = fields[spec.mode]
        filter_field = spec.data_type.replace("-", "_") + "." + field
        arguments["filter"] = f'{filter_field} >= "{literal(start)}" AND {filter_field} < "{literal(end)}"'
        if spec.mode in {"sleep", "exercise"}:
            arguments["pageSize"] = 25
    rollup = spec.mode in {"daily", "hourly"}
    delays = iter((0.5, 1.0))
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise HealthError(Error.LIMIT)
        try:
            if rollup:
                page = get_json(session, token, resource, body=arguments, timeout=min(TIMEOUT, remaining))
            else:
                page = get_json(session, token, resource, params=arguments, timeout=min(TIMEOUT, remaining))
            break
        except HealthError as error:
            delay = next(delays, None)
            if (
                error.kind not in {Error.NETWORK, Error.RATE_LIMIT} or delay is None
                or error.retry_after > 4 or time.monotonic() + max(delay, error.retry_after) >= deadline
            ):
                raise
            time.sleep(max(delay, error.retry_after))

    field = "rollupDataPoints" if rollup else "dataPoints"
    points = page.get(field, [])
    next_token = page.get("nextPageToken", "")
    if (
        not isinstance(points, list) or len(points) > arguments["pageSize"]
        or not isinstance(next_token, str) or len(next_token) > 16384
        or (page and field not in page and "nextPageToken" not in page)
    ):
        raise HealthError(Error.RESPONSE)
    if next_token and next_token == page_token:
        raise HealthError(Error.PAGE_TOKEN)
    return points, next_token


def integer(value):
    number = Decimal(value)
    if not number.is_finite() or number != number.to_integral_value():
        raise ValueError
    return int(number)


def google_date(value):
    return date(*(integer(value[key]) for key in ("year", "month", "day")))


def physical_time(value):
    parsed = parse_datetime(value)
    if parsed is None or parsed.utcoffset() is None:
        raise ValueError
    return parsed.astimezone(timezone.utc)


def observation_time(spec, point, value):
    if spec.mode == "daily":
        return google_date(point["civilStartTime"]["date"]), [point["civilStartTime"], point["civilEndTime"]]
    if spec.mode == "hourly":
        start = physical_time(point["startTime"])
        if (
            start.minute or start.second or start.microsecond
            or physical_time(point["endTime"]) - start != timedelta(hours=1)
        ):
            raise ValueError
        return start.date(), [point["startTime"], point["endTime"]]
    if spec.mode == "sample":
        sample = value["sampleTime"]
        return physical_time(sample["physicalTime"]).date(), sample
    if spec.mode == "date":
        return google_date(value["date"]), value["date"]

    interval = value["interval"]
    start = physical_time(interval["startTime"])
    end = physical_time(interval["endTime"])
    if end < start:
        raise ValueError
    if spec.mode == "sleep":
        civil, instant, offset = "civilEndTime", end, "endUtcOffset"
    else:
        civil, instant, offset = "civilStartTime", start, "startUtcOffset"
    if civil in interval:
        day = google_date(interval[civil]["date"])
    else:
        offset_text = interval[offset]
        if not offset_text.endswith("s"):
            raise ValueError
        day = (instant + timedelta(seconds=integer(offset_text[:-1]))).date()
    return day, interval


METRICS = {
    "steps-day": (("countSum", "Schritte", ""),),
    "steps-hour": (("countSum", "Schritte", ""),),
    "distance": (("millimetersSum", "Strecke", "km"),),
    "sleep": (("minutesAsleep", "Schlafdauer", "min"),),
    "exercise": (("distanceMillimeters", "Strecke", "km"),),
    "heart-rate": (("beatsPerMinute", "Herzfrequenz", "bpm"),),
    "resting-heart-rate": (("beatsPerMinute", "Ruhepuls", "bpm"),),
    "hrv": (
        ("rootMeanSquareOfSuccessiveDifferencesMilliseconds", "RMSSD", "ms"),
        ("standardDeviationMilliseconds", "SDNN", "ms"),
    ),
    "hrv-day": (("averageHeartRateVariabilityMilliseconds", "RMSSD", "ms"),),
    "vo2-max": (("vo2Max", "VO₂max", "ml/kg/min"),),
    "vo2-max-day": (("vo2Max", "VO₂max", "ml/kg/min"),),
    "vo2-max-run": (("runVo2Max", "VO₂max", "ml/kg/min"),),
}


def numeric_metrics(spec, value):
    if spec.mode == "sleep":
        value = value.get("summary", {})
    elif spec.mode == "exercise":
        value = value.get("metricsSummary", {})
    metrics = {}
    for field, _, _ in METRICS[spec.key]:
        if field in value:
            number = Decimal(value[field])
            if not number.is_finite() or not 0 <= number <= 10**17:
                raise ValueError
            metrics[field] = str(number)
    return metrics


@sensitive_variables()
def archive_key(index_secret, field, value):
    return salted_hmac(f"health.archive.{field}", value, secret=index_secret, algorithm="sha256").hexdigest()


@dataclass(frozen=True)
class ArchivePoint:
    key: str
    day: date
    payload: dict
    route_id: str = ""
    route_revision: str = ""

    @sensitive_variables()
    def encrypt(self, cipher):
        return cipher.encrypt(json.dumps(self.payload, sort_keys=True, default=str).encode())


@sensitive_variables()
def parse_point(index_secret, google_id, spec, point, start, end):
    try:
        if not isinstance(point, dict):
            raise ValueError
        if spec.key == "weight":
            weight = parse_weight(google_id, point)
            if not start <= weight.measured_at.astimezone(timezone.utc).date() < end:
                raise ValueError
            return weight
        if spec.mode in {"daily", "hourly"} and spec.field not in point:
            # Google's empty rollup buckets indicate missing observations.
            return None
        value = point[spec.field]
        day, observation = observation_time(spec, point, value)
        if not start <= day < end:
            raise ValueError
        metrics = numeric_metrics(spec, value)
        source = point.get("dataSource", {})
        if not isinstance(source, dict):
            raise ValueError
        name = point.get("name", "")
        if not isinstance(name, str):
            raise ValueError
        if name:
            prefix, _, identifier = name.rpartition("/")
            if not identifier or prefix not in {
                f"users/{google_id}/dataTypes/{spec.data_type}/dataPoints",
                f"users/me/dataTypes/{spec.data_type}/dataPoints",
            }:
                raise ValueError
            identity = ("id", identifier)
        elif spec.mode in {"daily", "hourly"}:
            identity = (
                "window",
                day.isoformat() if spec.mode == "daily" else physical_time(observation[0]).isoformat(),
            )
        else:
            identity = ("observation", observation, source, metrics)
        key = archive_key(index_secret, spec.key, json.dumps(identity, default=str, sort_keys=True))
        payload = {"time": observation, "source": source, "metrics": metrics}
        for field in ("displayName", "exerciseType", "activeDuration", "type", "estimated", "measurementMethod"):
            if field in value:
                payload[field] = value[field]
        if spec.mode == "exercise":
            metadata = value.get("exerciseMetadata") or {}
            if isinstance(metadata, dict) and isinstance(metadata.get("hasGps"), bool):
                payload["hasGps"] = metadata["hasGps"]
            if payload.get("hasGps") and name and identifier.isascii() and identifier.isdigit():
                revision = archive_key(index_secret, "route", str(value.get("updateTime") or ""))
                return ArchivePoint(key, day, payload, identifier, revision)
        return ArchivePoint(key, day, payload)
    except (AttributeError, InvalidOperation, KeyError, TypeError, ValueError, OverflowError):
        raise HealthError(Error.RESPONSE) from None
