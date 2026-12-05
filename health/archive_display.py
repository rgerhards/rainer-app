import json
from decimal import Decimal

from django.views.decorators.debug import sensitive_variables

from .archive_api import METRICS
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
        "start": stamp(start), "end": stamp(end), "metrics": metrics, "origin": origin,
        "activity": payload.get("displayName") or payload.get("exerciseType"), "estimated": payload.get("estimated"),
    }
