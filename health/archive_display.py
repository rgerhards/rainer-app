import json
import re
from decimal import Decimal

from django.views.decorators.debug import sensitive_variables

from .archive_api import METRICS, physical_time
from .google import decrypt


@sensitive_variables()
def display_point(spec, record, cipher):
    payload = json.loads(decrypt(cipher, record.encrypted_payload))
    observation = payload["time"]
    if spec.mode == "sample":
        start, end = observation["physicalTime"], ""
    elif spec.mode in {"sleep", "exercise"}:
        start, end = observation["startTime"], observation["endTime"]
    elif spec.mode == "hourly":
        start, end = observation
    else:
        start = end = ""

    def stamp(value):
        return value.replace("T", " ").removesuffix("Z") + " UTC" if value.endswith("Z") else value.replace("T", " ")

    metrics = []
    if spec.mode == "exercise" and isinstance(payload.get("activeDuration"), str):
        duration = payload["activeDuration"]
        if re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,9})?s", duration):
            minutes = round(Decimal(duration[:-1]) / 60, 1)
            metrics.append(("Aktivzeit", str(minutes).removesuffix(".0").replace(".", ","), "min"))
    for field, label, unit in METRICS[spec.key]:
        if field in payload["metrics"]:
            value = Decimal(payload["metrics"][field])
            if unit == "km":
                value /= 1_000_000
            metrics.append((label, format(value.normalize(), "f").replace(".", ","), unit))

    source = payload["source"]
    device = source.get("device", {})
    application = source.get("application", {})
    origin = (
        device.get("displayName") or device.get("manufacturer") or application.get("packageName")
        or source.get("platform")
    )
    if spec.mode in {"hourly", "daily"}:
        origin = "Von Google Health zusammengeführt"
    return {
        "pk": record.pk, "start": stamp(start), "end": stamp(end), "metrics": metrics, "origin": origin,
        "has_gps": payload.get("hasGps"),
        "started_at": physical_time(start) if spec.mode == "exercise" else None,
        "ended_at": physical_time(end) if spec.mode == "exercise" else None,
        "activity": payload.get("displayName") or payload.get("exerciseType"), "estimated": payload.get("estimated"),
    }
