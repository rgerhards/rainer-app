import re

from django.db import transaction

from accounts.models import Account

from .models import VehicleSet


MAX_VEHICLES = 64
MAX_NAME_LENGTH = 80
TAG_PATTERN = r"[0-9a-f]{16}"


def validate_name(name):
    if (
        not isinstance(name, str) or not name.strip() or name != name.strip()
        or len(name.encode("utf-16-le")) > 2 * MAX_NAME_LENGTH
        or any(ord(char) < 32 for char in name)
    ):
        raise ValueError


def _validated_rows(rows):
    if not isinstance(rows, list) or len(rows) > MAX_VEHICLES:
        raise ValueError
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or row.keys() != {"tag", "name"}:
            raise ValueError
        tag = row["tag"]
        if not isinstance(tag, str) or not re.fullmatch(TAG_PATTERN, tag) or tag in seen:
            raise ValueError
        validate_name(row["name"])
        seen.add(tag)
    return sorted(rows, key=lambda row: row["tag"])


def read_vehicles(account):
    current = VehicleSet.objects.filter(account=account).values_list("revision", "vehicles").first()
    return current if current is not None else (0, [])


def replace_vehicles(account, revision, rows):
    if type(revision) is not int or revision < 0:
        raise ValueError
    rows = _validated_rows(rows)
    with transaction.atomic():
        Account.objects.select_for_update().values_list("pk", flat=True).get(pk=account.pk)
        current_revision, current = read_vehicles(account)
        if revision <= current_revision and rows == current:
            return current_revision, current, False
        if revision != current_revision:
            return current_revision, current, True
        next_revision = current_revision + 1
        VehicleSet.objects.update_or_create(account=account, defaults={"revision": next_revision, "vehicles": rows})
        return next_revision, rows, False
