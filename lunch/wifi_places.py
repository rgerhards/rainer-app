from uuid import UUID

from django.db import transaction

from accounts.models import Account

from .models import WifiPlaceSet


MAX_PLACES = 256
ROW_FIELDS = {"id", "poi", "name", "area", "ssid", "lat", "lon", "radius", "home", "pause"}


def _uuid(value):
    if not isinstance(value, str) or len(value) != 36:
        raise ValueError
    parsed = str(UUID(value))
    if parsed != value.lower():
        raise ValueError
    return parsed


def _label(value, limit, *, required=False):
    if (
        not isinstance(value, str) or (required and not value)
        or len(value.encode("utf-16-le")) > 2 * limit
        or any(ord(char) < 32 for char in value)
    ):
        raise ValueError


def _validate_ssid(value):
    if not isinstance(value, str) or "\0" in value:
        raise ValueError
    display = value[1:-1] if len(value) >= 2 and value[0] == value[-1] == '"' else value
    if not display or len(display.encode("utf-8")) > 64:
        raise ValueError


def _coordinate(value, limit):
    if type(value) not in (int, float) or not -limit <= value <= limit:
        raise ValueError


def _validated_rows(rows):
    if not isinstance(rows, list) or len(rows) > MAX_PLACES:
        raise ValueError
    result = []
    ids = set()
    groups = {}
    home_poi = None
    for row in rows:
        if not isinstance(row, dict) or row.keys() != ROW_FIELDS:
            raise ValueError
        area_id, poi_id = _uuid(row["id"]), _uuid(row["poi"])
        if area_id in ids:
            raise ValueError
        ids.add(area_id)
        _label(row["name"], 80, required=True)
        _label(row["area"], 60)
        _validate_ssid(row["ssid"])
        _coordinate(row["lat"], 90)
        _coordinate(row["lon"], 180)
        radius = row["radius"]
        if type(radius) is not int or not 25 <= radius <= 1000:
            raise ValueError
        if type(row["home"]) is not bool or type(row["pause"]) is not bool:
            raise ValueError
        shared = (row["name"], row["ssid"], row["home"], row["pause"])
        if groups.setdefault(poi_id, shared) != shared:
            raise ValueError
        if row["home"]:
            if home_poi is not None and home_poi != poi_id:
                raise ValueError
            home_poi = poi_id
        result.append({**row, "id": area_id, "poi": poi_id})
    return result


def read_places(account):
    current = WifiPlaceSet.objects.filter(account=account).values_list("revision", "places").first()
    return current if current is not None else (0, [])


def replace_places(account, revision, rows):
    if type(revision) is not int or revision < 0:
        raise ValueError
    rows = _validated_rows(rows)
    with transaction.atomic():
        # Lock the account even before its first place set exists.
        Account.objects.select_for_update().values_list("pk", flat=True).get(pk=account.pk)
        current_revision, current_rows = read_places(account)
        if revision <= current_revision and rows == current_rows:
            return current_revision, current_rows, False
        if revision != current_revision:
            return current_revision, current_rows, True
        next_revision = current_revision + 1
        WifiPlaceSet.objects.update_or_create(
            account=account, defaults={"revision": next_revision, "places": rows},
        )
        return next_revision, rows, False
