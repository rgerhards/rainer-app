"""Überträgt Messungen an die Annahmestelle der Wetterseite.

Schnittstelle: rgerhards/rainer-gerhards.de, apps/wetter/deploy/annahme.md.
Ausgeschaltet, solange RAIN_SYNC_ENABLED nicht 1 ist.
"""
import json
import re

import requests
from django.conf import settings
from django.db.models import F
from django.utils import timezone

from .models import SNOW_SWITCH, Measurement, SyncState

BATCH = 200  # Mit längsten Bemerkungen kann auch das zu groß sein, dann halbiert 413 das Paket.
TIMEOUT = (10, 30)
OLD_SNOW = "Schnee vor Juli 2023 kann die Annahmestelle nicht darstellen."


class SyncError(Exception):
    """Die Übertragung ist unvollständig. Der Text enthält weder Messwerte noch Zugangsdaten."""


def enabled_for(user):
    return settings.RAIN_SYNC_ENABLED and user.get_username() == settings.RAIN_SYNC_USER


def _pending(owner):
    return Measurement.objects.unsent(owner).exclude(rejected_version=F("version"))


def _number(value):
    return None if value is None else f"{value:f}"


def _payload(row):
    # Vor SNOW_SWITCH hätten die Schneefelder auf dem Server eine andere Bedeutung.
    snow = not row.deleted and timezone.localdate(row.measured_at) >= SNOW_SWITCH
    return {
        "kennung": str(row.uid),
        "version": row.version,
        "zeit": timezone.localtime(row.measured_at).isoformat(),
        "menge_mm": _number(row.amount),
        "schnee_cm": _number(row.snow_depth) if snow else None,
        "liegt_schnee": row.snow_cover if snow else None,
        "bemerkung": row.note,
        "geloescht": row.deleted,
        "ersetzt_zeit": row.legacy_at,
    }


def _reject(rows, error):
    for row in rows:
        # Eine inzwischen geänderte Messung hat eine neue Version und wird wieder gesendet.
        Measurement.objects.filter(pk=row.pk, version=row.version).update(
            rejected_version=row.version, sync_error=error[:200])


def _post(rows):
    body = json.dumps({"messungen": [_payload(row) for row in rows]}, ensure_ascii=False).encode()
    try:
        return requests.post(
            settings.RAIN_SYNC_URL, data=body, timeout=TIMEOUT, allow_redirects=False,
            cert=(settings.RAIN_SYNC_CERT, settings.RAIN_SYNC_KEY),
            headers={"Authorization": f"Bearer {settings.RAIN_SYNC_TOKEN}", "Content-Type": "application/json"},
        )
    except (requests.RequestException, OSError) as error:
        raise SyncError(f"Verbindung fehlgeschlagen ({type(error).__name__}).") from None


def _json(response):
    try:
        data = response.json()
    except ValueError:
        data = None
    return data if isinstance(data, dict) else {}


def _confirm(rows, response):
    saved = _json(response).get("gespeichert")
    if not isinstance(saved, dict) or any(type(saved.get(str(row.uid))) is not int for row in rows):
        raise SyncError("Die Antwort der Annahmestelle ist nicht lesbar.")
    for row in rows:
        version = saved[str(row.uid)]
        if version < row.version:
            raise SyncError("Die Annahmestelle hat eine Messung nicht übernommen.")
        # Nach einer Rücksicherung der App kann der Server weiter sein. Nicht stillschweigend
        # übergehen: Der Hinweis bleibt, bis jemand die Messung in der App ändert.
        newer = version > row.version
        Measurement.objects.filter(pk=row.pk).update(synced_version=version)
        if newer:
            _reject([row], "Der Server hat einen neueren Stand.")
        else:
            Measurement.objects.filter(pk=row.pk, version=row.version).update(rejected_version=None, sync_error="")
    # Löschmarken übernommener Altdaten bleiben, sonst holte ein erneuter Import sie zurück.
    Measurement.objects.filter(
        pk__in=[row.pk for row in rows], deleted=True, legacy_at__isnull=True, synced_version=F("version"),
    ).delete()


def _bad_positions(response, count):
    places = _json(response).get("stellen")
    found = set()
    for place in places if isinstance(places, list) else []:
        match = re.match(r"messungen\.(\d+)(?:\.|$)", str(place.get("feld", ""))) if isinstance(place, dict) else None
        if match and int(match[1]) < count:
            found.add(int(match[1]))
    return found or set(range(count))


def _hold_old_snow(rows):
    """Hält Werte zurück, die der Server falsch deuten würde, und gibt die übrigen Zeilen zurück."""
    held = [row for row in rows if not row.deleted and timezone.localdate(row.measured_at) < SNOW_SWITCH
            and (row.snow_depth or row.new_snow or row.snow_cover)]
    _reject(held, OLD_SNOW)
    return [row for row in rows if row not in held]


def _transfer(owner):
    queue = list(_pending(owner).order_by("measured_at", "pk").values_list("pk", flat=True))
    size = BATCH
    while queue:
        batch = queue[:size]
        # Erst merken, dass gesendet wird: Danach hinterlässt jedes Löschen eine Löschmarke.
        Measurement.objects.filter(pk__in=batch, synced_version=None).update(synced_version=0)
        rows = _hold_old_snow(list(_pending(owner).filter(pk__in=batch).order_by("measured_at", "pk")))
        if not rows:
            queue = queue[size:]
            continue
        response = _post(rows)
        status = response.status_code
        if status == 200:
            _confirm(rows, response)
            queue = queue[size:]
        elif status == 413 and len(batch) > 1:
            size = max(1, len(batch) // 2)
        elif status == 413:
            _reject(rows, "Die Annahmestelle hält die Messung für zu groß.")
            queue = queue[size:]
        elif status == 422:
            bad = _bad_positions(response, len(rows))
            _reject([rows[index] for index in bad], "Die Annahmestelle hält die Messung für ungültig.")
        elif status == 409:
            names = _json(response).get("kennungen")
            bad = [row for row in rows if isinstance(names, list) and str(row.uid) in names]
            _reject(bad or rows, "Die Kennung gehört auf dem Server einem anderen Absender.")
        elif status in (401, 403):
            SyncState.objects.filter(owner=owner).update(blocked=True)
            raise SyncError(f"Die Annahmestelle verweigert den Zugriff (HTTP {status}).")
        else:
            raise SyncError(f"Die Annahmestelle ist nicht bereit (HTTP {status}).")


def sync(owner, *, retry=False):
    """Sendet alle offenen Änderungen. Gibt die Anzahl abgelehnter Messungen zurück."""
    if not (settings.RAIN_SYNC_URL.startswith("https://") and settings.RAIN_SYNC_TOKEN
            and settings.RAIN_SYNC_CERT and settings.RAIN_SYNC_KEY):
        raise SyncError("Die Übertragung ist unvollständig eingerichtet.")
    state, _ = SyncState.objects.get_or_create(owner=owner)
    if retry:
        SyncState.objects.filter(pk=state.pk).update(blocked=False)
        Measurement.objects.unsent(owner).update(rejected_version=None, sync_error="")
    elif state.blocked:
        raise SyncError(state.error)
    try:
        _transfer(owner)
    except SyncError as error:
        SyncState.objects.filter(pk=state.pk).update(error=str(error))
        raise
    SyncState.objects.filter(pk=state.pk).update(error="", succeeded_at=timezone.now())
    return Measurement.objects.filter(owner=owner, rejected_version=F("version")).count()


def status(user):
    """Angaben für die Übersicht, None ohne eingeschaltete Übertragung."""
    if not enabled_for(user):
        return None
    state = SyncState.objects.filter(owner=user).first()
    return {
        "error": state.error if state else "",
        "succeeded_at": state.succeeded_at if state else None,
        "pending": _pending(user).count(),
        "rejected": Measurement.objects.filter(owner=user, rejected_version=F("version")),
    }
