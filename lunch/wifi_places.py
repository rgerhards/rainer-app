from uuid import UUID

from django.db import transaction

from accounts.models import Account

from .models import WifiPlaceSet


MAX_PLACES = 256
MAX_SSIDS = 8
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
    if not isinstance(value, str) or any(c in value for c in ("\0", "\n", "\r")):
        raise ValueError
    display = value[1:-1] if len(value) >= 2 and value[0] == value[-1] == '"' else value
    if not display or len(display.encode("utf-8")) > 64:
        raise ValueError
    return display


def _networks(row):
    # Keep the original single-network representation for old installations.
    if "ssids" not in row:
        _validate_ssid(row["ssid"])
        return (row["ssid"],)
    values = row["ssids"]
    if (not isinstance(values, list) or not 2 <= len(values) <= MAX_SSIDS
            or values[0] != row["ssid"]
            or len({_validate_ssid(value) for value in values}) != len(values)):
        raise ValueError
    return tuple(values)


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
        if not isinstance(row, dict) or row.keys() not in (ROW_FIELDS, ROW_FIELDS | {"ssids"}):
            raise ValueError
        area_id, poi_id = _uuid(row["id"]), _uuid(row["poi"])
        if area_id in ids:
            raise ValueError
        ids.add(area_id)
        _label(row["name"], 80, required=True)
        _label(row["area"], 60)
        networks = _networks(row)
        _coordinate(row["lat"], 90)
        _coordinate(row["lon"], 180)
        radius = row["radius"]
        if type(radius) is not int or not 25 <= radius <= 1000:
            raise ValueError
        if type(row["home"]) is not bool or type(row["pause"]) is not bool:
            raise ValueError
        shared = (row["name"], networks, row["home"], row["pause"])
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


def legacy_view(rows):
    return [{key: value for key, value in row.items() if key != "ssids"} for row in rows]


def _restore_networks(current, incoming):
    """Single-SSID apps may edit circles but cannot discard unseen networks."""
    networks = {row["poi"]: row["ssids"] for row in current if "ssids" in row}
    if not networks:
        return incoming
    primary = {row["poi"]: row["ssid"] for row in incoming}
    if any(primary.get(poi) != names[0] for poi, names in networks.items()):
        return None
    return [{**row, "ssids": networks[row["poi"]]} if row["poi"] in networks else row
            for row in incoming]


def replace_places(account, revision, rows, *, multi_ssid=True):
    if type(revision) is not int or revision < 0:
        raise ValueError
    rows = _validated_rows(rows)
    if not multi_ssid and any("ssids" in row for row in rows):
        raise ValueError
    with transaction.atomic():
        # Lock the account even before its first place set exists.
        Account.objects.select_for_update().values_list("pk", flat=True).get(pk=account.pk)
        current_revision, current_rows = read_places(account)
        if not multi_ssid:
            rows = _restore_networks(current_rows, rows)
            if rows is None:
                return current_revision, current_rows, True
        if revision <= current_revision and rows == current_rows:
            return current_revision, current_rows, False
        if revision != current_revision:
            return current_revision, current_rows, True
        next_revision = current_revision + 1
        WifiPlaceSet.objects.update_or_create(
            account=account, defaults={"revision": next_revision, "places": rows},
        )
        return next_revision, rows, False
