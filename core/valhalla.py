"""Bounded requests to the configured private Valhalla service."""

import json
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from django.views.decorators.debug import sensitive_variables


URL_PREFIX = "valhalla+"
# 172 means every pair of fixes exceeds the trace breakage distance.
NO_PATH_CODES = {154, 170, 171, 172, 441, 442, 443, 444}
NO_PATH_STATUSES = {"NoRoute", "NoSegment", "NoMatch"}


class ValhallaUnavailable(Exception):
    """The service failed rather than rejecting a particular trajectory."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@sensitive_variables()
def request_valhalla(base, action, payload, *, timeout=3, max_bytes=1_000_000):
    try:
        server = urlsplit(base)
        if server.scheme not in {"http", "https"} or not server.hostname or (
            server.query or server.fragment or server.username is not None
        ):
            raise ValhallaUnavailable
        request = Request(
            f"{base.rstrip('/')}/{action}",
            data=json.dumps({"costing": "auto", **payload}, allow_nan=False).encode(),
            headers={"Content-Type": "application/json"},
        )
        opener = build_opener(ProxyHandler({}), _NoRedirect())
        try:
            with opener.open(request, timeout=timeout) as response:
                body = response.read(max_bytes + 1)
        except HTTPError as exc:
            try:
                if exc.code != 400:
                    raise ValhallaUnavailable from None
                body = exc.read(max_bytes + 1)
            finally:
                exc.close()
        if len(body) > max_bytes:
            raise ValhallaUnavailable
        result = json.loads(body)
        if not isinstance(result, dict):
            raise ValhallaUnavailable
        if result.get("error_code") in NO_PATH_CODES or result.get("code") in NO_PATH_STATUSES:
            return None
        if "error_code" in result or "error" in result or ("code" in result and result["code"] != "Ok"):
            raise ValhallaUnavailable
        return result
    except (OSError, HTTPException, TypeError, ValueError, RecursionError):
        raise ValhallaUnavailable from None


def route_locations(points, radiuses, *, through=False):
    """Bound each snap search and retain a leg at every requested location."""
    return [
        {
            "lat": round(float(lat), 6), "lon": round(float(lon), 6),
            "type": "break_through" if through and 0 < i < len(points) - 1 else "break",
            "radius": radius, "search_cutoff": radius, "minimum_reachability": 0,
        }
        for i, ((lat, lon), radius) in enumerate(zip(points, radiuses, strict=True))
    ]


def decode_shape(encoded, max_points):
    """Decode Valhalla's polyline6 into a bounded list of [lat, lon] pairs."""
    if not isinstance(encoded, str):
        raise ValueError("Invalid polyline")
    values = iter(encoded)
    position = [0, 0]
    points = []
    while (first := next(values, None)) is not None:
        if len(points) == max_points:
            raise ValueError("Too many route points")
        for axis in (0, 1):
            value = 0
            char = first if axis == 0 else next(values, "")
            for shift in range(0, 31, 5):
                if not char or not 63 <= ord(char) <= 126:
                    raise ValueError("Invalid polyline")
                chunk = ord(char) - 63
                value |= (chunk & 31) << shift
                if chunk < 32:
                    break
                char = next(values, "")
            else:
                raise ValueError("Invalid polyline")
            position[axis] += ~(value >> 1) if value & 1 else value >> 1
        lat, lon = (number / 1_000_000 for number in position)
        if not -90 <= lat <= 90 or not -180 <= lon <= 180:
            raise ValueError("Invalid route coordinate")
        points.append([lat, lon])
    return points
