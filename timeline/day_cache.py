"""Encrypted daily geometry. Validate all three input versions even on a warm read."""
import base64
import hashlib
import json
import zlib
from datetime import date, datetime
from types import SimpleNamespace

from cryptography.fernet import Fernet, InvalidToken
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.debug import sensitive_variables

from . import maps
from .map_versions import google_version, health_version
from .models import DayMapCache
from .track_fallback import _owned_tracks, day_tracks

# Bump when rendering, sampling or the stored source representation changes.
MAP_VERSION = 1


def day_key(owner, day):
    return salted_hmac("timeline.day", f"{owner.pk}:{day}", algorithm="sha256").hexdigest()


def _cipher(owner):
    key = salted_hmac("timeline.map", str(owner.pk), algorithm="sha256").digest()
    return Fernet(base64.urlsafe_b64encode(key))


@sensitive_variables()
def cached_days(owner):
    cipher = _cipher(owner)
    rows = DayMapCache.objects.filter(owner=owner).values_list("day_key", "encrypted_day")
    for key, token in rows.iterator():
        try:
            day = date.fromisoformat(cipher.decrypt(bytes(token)).decode())
        except (InvalidToken, ValueError):
            continue
        if key == day_key(owner, day):
            yield day


@sensitive_variables()
def _versions(owner, day):
    tracks = _owned_tracks(owner)
    rows = [] if tracks is None else list(day_tracks(tracks, day).values_list(
        "pk", "source_sha256", "point_count", "analysis_version", "started_at", "ended_at",
    ))
    return [google_version(owner, day), hashlib.sha256(repr(rows).encode()).hexdigest(), health_version(owner, day)]


@sensitive_variables()
def _pack(cipher, identity, versions, data):
    raw = json.dumps([identity, versions, data], separators=(",", ":"), default=datetime.isoformat)
    return cipher.encrypt(zlib.compress(raw.encode(), level=1))


@sensitive_variables()
def _unpack(cipher, token, identity):
    try:
        stored, versions, data = json.loads(zlib.decompress(cipher.decrypt(bytes(token))))
        if stored == identity:
            return versions, data
    except (InvalidToken, ValueError, zlib.error):
        pass
    return None, None


def _restore(source, google):
    segments, limited = source

    def point(item):
        stamp, coordinates = item
        instant = datetime.fromisoformat(stamp) if stamp else None
        if google:
            return SimpleNamespace(observed_at=instant, latitude=coordinates[0], longitude=coordinates[1])
        return instant, coordinates

    return [[point(item) for item in segment] for segment in segments], limited


@sensitive_variables()
def cached_day_map(owner, day):
    key = day_key(owner, day)
    identity = [MAP_VERSION, key, timezone.get_current_timezone_name()]
    versions = _versions(owner, day)
    cipher = _cipher(owner)
    if versions[2] is not None:
        # Preserve the Health key boundary for both the final map and its inputs.
        from health.google import data_cipher
        cipher = data_cipher()

    row = DayMapCache.objects.defer("encrypted_sources").filter(owner=owner, day_key=key).first()
    previous, saved = None, None
    if row:
        previous, result = _unpack(cipher, row.encrypted_data, identity + ["map"])
        if previous == versions:
            return tuple(result)
        previous, saved = _unpack(cipher, row.encrypted_sources, identity + ["sources"])

    inputs = []
    for index, load in enumerate((maps._day_point_segments, maps.timed_track_segments, maps.timed_health_segments)):
        if index == 2 and versions[index] is None:
            inputs.append(([], False))
        elif previous and previous[index] == versions[index]:
            inputs.append(_restore(saved[index], index == 0))
        else:
            inputs.append(load(owner, day))
    result = maps.combine_day_map(*inputs)
    # A concurrent import may have committed between reading versions and geometry.
    google, limited = inputs[0]
    inputs[0] = [[[(p.observed_at, [p.latitude, p.longitude]) for p in segment] for segment in google], limited]
    defaults = {
        "encrypted_day": _cipher(owner).encrypt(day.isoformat().encode()),
        "encrypted_data": _pack(cipher, identity + ["map"], versions, result),
        "encrypted_sources": _pack(cipher, identity + ["sources"], versions, inputs),
    }
    with transaction.atomic():
        if versions[2] is not None:
            from health.models import GoogleHealthConnection
            # Serialize publication with removal of the local Health archive.
            GoogleHealthConnection.objects.select_for_update().filter(owner=owner).exists()
        if versions != _versions(owner, day):
            return maps.mixed_day_map(owner, day)
        DayMapCache.objects.update_or_create(owner=owner, day_key=key, defaults=defaults)
    return result
