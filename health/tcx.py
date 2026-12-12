import re
from time import monotonic
from xml.etree.ElementTree import ParseError

import requests
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from django.utils.dateparse import parse_datetime
from django.views.decorators.debug import sensitive_variables
from urllib3.exceptions import HTTPError

from .google import API, TIMEOUT, Error, HealthError, retry_after_seconds

MAX_TCX_BYTES = 12 * 1024 * 1024
CHUNK_SIZE = 64 * 1024
EXERCISE_ID = re.compile(r"[0-9]{1,19}")
TCX_NAMESPACE = "{http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2}"


@sensitive_variables()
def fetch_tcx(session, token, identifier, deadline):
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise HealthError(Error.LIMIT)
    if type(identifier) is int and 0 < identifier <= 2**63 - 1:
        identifier = str(identifier)
    if not isinstance(identifier, str) or not EXERCISE_ID.fullmatch(identifier):
        raise HealthError(Error.RESPONSE)
    if not 0 < int(identifier) <= 2**63 - 1:
        raise HealthError(Error.RESPONSE)

    url = f"{API}/users/me/dataTypes/exercise/dataPoints/{identifier}:exportExerciseTcx"
    request = requests.Request(
        "GET", url, params={"alt": "media", "partialData": "true"},
        headers={"Accept-Encoding": "identity"},
    )
    try:
        prepared = session.prepare_request(request)
        prepared.headers["Authorization"] = f"Bearer {token}"
        options = session.merge_environment_settings(prepared.url, {}, True, None, None)
        options["timeout"] = min(TIMEOUT, remaining)
        # Session.send may read a redirect body to prepare the next request even with redirects disabled.
        with session.get_adapter(prepared.url).send(prepared, **options) as response:
            if monotonic() >= deadline:
                raise HealthError(Error.LIMIT)
            if response.status_code == 401:
                raise HealthError(Error.TOKEN)
            if response.status_code == 403:
                raise HealthError(Error.ACCESS)
            if response.status_code == 429 or response.status_code >= 500:
                delay = retry_after_seconds(response.headers.get("Retry-After", ""))
                kind = Error.RATE_LIMIT if response.status_code == 429 else Error.NETWORK
                raise HealthError(kind, delay)
            if response.status_code != 200 or response.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise HealthError(Error.RESPONSE)

            length = response.headers.get("Content-Length")
            if length is not None and (not re.fullmatch(r"[0-9]{1,20}", length) or int(length) > MAX_TCX_BYTES):
                raise HealthError(Error.RESPONSE)
            content = bytearray()
            # read1 returns after an available read, so slow transfers can be checked against the deadline.
            read1 = getattr(response.raw, "read1", None)
            chunks = iter(lambda: read1(CHUNK_SIZE), b"") if read1 else response.iter_content(CHUNK_SIZE)
            for chunk in chunks:
                if monotonic() >= deadline:
                    raise HealthError(Error.LIMIT)
                if len(content) + len(chunk) > MAX_TCX_BYTES:
                    raise HealthError(Error.RESPONSE)
                content.extend(chunk)
            if monotonic() >= deadline:
                raise HealthError(Error.LIMIT)
            if not content or (length is not None and len(content) != int(length)):
                raise HealthError(Error.RESPONSE)
            return bytes(content)
    except (requests.RequestException, HTTPError, OSError):
        raise HealthError(Error.LIMIT if monotonic() >= deadline else Error.NETWORK) from None


@sensitive_variables()
def parse_tcx(content, *, include_times=False):
    if len(content) > MAX_TCX_BYTES:
        raise HealthError(Error.RESPONSE)
    try:
        root = ElementTree.fromstring(content, forbid_dtd=True)
    except (DefusedXmlException, ParseError, LookupError, ValueError):
        raise HealthError(Error.RESPONSE) from None
    if root.tag == f"{TCX_NAMESPACE}TrainingCenterDatabase":
        namespace = TCX_NAMESPACE
    elif root.tag == "TrainingCenterDatabase":
        namespace = ""
    else:
        raise HealthError(Error.RESPONSE)
    activities = root.findall(f"{namespace}Activities/{namespace}Activity")
    if len(activities) != 1:
        raise HealthError(Error.RESPONSE)

    tracks = activities[0].iterfind(f"{namespace}Lap/{namespace}Track")
    segments = []
    for track in tracks:
        segment = []
        for point in track.iterfind(f"{namespace}Trackpoint"):
            coordinates = _coordinates(point, namespace)
            if coordinates is not None and include_times:
                coordinates = _timed_coordinates(point, namespace, coordinates)
            if coordinates is not None:
                segment.append(coordinates)
            elif segment:
                segments.append(segment)
                segment = []
        if segment:
            segments.append(segment)
    return segments


@sensitive_variables()
def _timed_coordinates(point, namespace, coordinates):
    try:
        timestamp = parse_datetime(point.findtext(f"{namespace}Time", ""))
    except ValueError:
        return None
    if timestamp is not None and timestamp.utcoffset() is not None:
        return timestamp, coordinates
    return None


@sensitive_variables()
def _coordinates(point, namespace):
    position = point.find(f"{namespace}Position")
    if position is None:
        return None
    try:
        latitude = float(position.findtext(f"{namespace}LatitudeDegrees", ""))
        longitude = float(position.findtext(f"{namespace}LongitudeDegrees", ""))
    except ValueError:
        return None
    if -90 <= latitude <= 90 and -180 <= longitude <= 180:
        return latitude, longitude
    return None
