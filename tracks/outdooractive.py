from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import tarfile
from tempfile import TemporaryFile

from django.contrib.auth import get_user_model
from django.db import transaction

from .gpx import MAX_GPX_BYTES, MAX_POINTS, analyze
from .models import Track
from .route_sample_v1 import route_geometry


MAX_MANIFEST_BYTES = 2 * 1024 * 1024
MAX_ARCHIVE_BYTES = 2 * 1024 * 1024 * 1024
MAX_TRACKS = 10_000
SOURCE_ID = re.compile(r"[0-9]{1,32}")
SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class ManifestEntry:
    source_id: str
    checksum: str
    size: int
    points: int

    @property
    def filename(self):
        return f"{self.source_id}.gpx"


def _read_manifest(raw):
    try:
        manifest = json.loads(raw)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ValueError("Das Exportmanifest ist kein gültiges JSON.") from error
    if not isinstance(manifest, dict):
        raise ValueError("Das Exportmanifest hat kein unterstütztes Format.")
    rows = manifest.get("tracks")
    count = manifest.get("count")
    if not isinstance(rows, list) or type(count) is not int or count != len(rows) or not 1 <= count <= MAX_TRACKS:
        raise ValueError("Die Trackanzahl im Exportmanifest stimmt nicht.")
    entries = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Ungültiger Trackeintrag im Exportmanifest.")
        source_id = row.get("id")
        if type(source_id) is int:
            source_id = str(source_id)
        checksum, size, points = row.get("sha256"), row.get("bytes"), row.get("trackpoints")
        if not isinstance(source_id, str) or not SOURCE_ID.fullmatch(source_id) or source_id in seen:
            raise ValueError("Ungültige oder doppelte Quell-ID im Exportmanifest.")
        if (
            not isinstance(checksum, str) or not SHA256.fullmatch(checksum)
            or type(size) is not int or not 1 <= size <= MAX_GPX_BYTES
            or type(points) is not int or not 0 <= points <= MAX_POINTS
        ):
            raise ValueError("Ungültige Prüfsumme, Dateigröße oder Punktzahl im Exportmanifest.")
        seen.add(source_id)
        entries.append(ManifestEntry(source_id, checksum, size, points))
    if sum(entry.size for entry in entries) > MAX_ARCHIVE_BYTES:
        raise ValueError("Der Export ist zu groß.")
    return entries


def _read_directory(path):
    def read(name, limit):
        entry = path / name
        if entry.is_symlink() or not entry.is_file():
            raise ValueError("Der Export enthält eine fehlende Datei oder einen Dateiverweis.")
        with entry.open("rb") as stream:
            return _read_limited(stream, limit)

    names = {entry.name for entry in path.iterdir() if entry.suffix.lower() == ".gpx"}
    return names, read


def _read_limited(stream, limit):
    raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Eine Datei im Export überschreitet die erwartete Größe.")
    return raw


def _read_tar(archive):
    members = {}
    for member in archive:
        name = member.name.removeprefix("./")
        if name in {"", "."} and member.isdir():
            continue
        if (
            not member.isfile() or member.issparse()
            or (name != "manifest.json" and not re.fullmatch(r"[0-9]{1,32}\.gpx", name))
            or name in members or len(members) >= MAX_TRACKS + 1
        ):
            raise ValueError("Das TAR enthält ungültige oder doppelte Einträge.")
        if not 0 <= member.size <= (MAX_MANIFEST_BYTES if name == "manifest.json" else MAX_GPX_BYTES):
            raise ValueError("Eine Datei im TAR überschreitet die unterstützte Größe.")
        members[name] = member

    def read(name, limit):
        if name not in members:
            raise ValueError("Eine erwartete Datei fehlt im TAR.")
        with archive.extractfile(members[name]) as stream:
            return _read_limited(stream, limit)

    return set(members) - {"manifest.json"}, read


@contextmanager
def open_export(source, stdin):
    path = Path(source)
    if source != "-" and path.is_dir():
        yield _read_directory(path)
        return
    if source != "-":
        if not path.is_file() or path.stat().st_size > MAX_ARCHIVE_BYTES:
            raise ValueError("TAR-Datei fehlt oder überschreitet die unterstützte Größe.")
        with tarfile.open(path, mode="r:") as archive:
            yield _read_tar(archive)
        return

    # Keep an unnamed, private buffer so manifest order is irrelevant and memory stays bounded.
    with TemporaryFile() as staging:
        received = 0
        while chunk := stdin.read(1024 * 1024):
            received += len(chunk)
            if received > MAX_ARCHIVE_BYTES:
                raise ValueError("Der TAR-Datenstrom überschreitet die unterstützte Größe.")
            staging.write(chunk)
        staging.seek(0)
        with tarfile.open(fileobj=staging, mode="r:") as archive:
            yield _read_tar(archive)


@transaction.atomic
def import_export(owner, names, read, *, apply):
    manifest_raw = read("manifest.json", MAX_MANIFEST_BYTES)
    entries = _read_manifest(manifest_raw)
    if names != {entry.filename for entry in entries}:
        raise ValueError("GPX-Dateien und Manifest bilden keine vollständige 1:1-Zuordnung.")
    if apply:
        get_user_model().objects.select_for_update().get(pk=owner.pk)
    existing = dict(Track.objects.filter(owner=owner).values_list("source_id", "source_sha256"))
    new = unchanged = flagged = point_count = byte_count = 0
    for index, entry in enumerate(entries, start=1):
        raw = read(entry.filename, entry.size)
        if len(raw) != entry.size or sha256(raw).hexdigest() != entry.checksum:
            raise ValueError(f"Größe oder SHA-256 stimmen für Manifest-Eintrag {index} nicht.")
        try:
            derived = analyze(raw)
        except ValueError as error:
            raise ValueError(f"Manifest-Eintrag {index}: {error}") from error
        if derived["point_count"] != entry.points:
            raise ValueError(f"Punktzahl stimmt für Manifest-Eintrag {index} nicht.")
        if entry.source_id in existing:
            if existing[entry.source_id] != entry.checksum:
                raise ValueError(f"Abweichende Originaldatei für bereits importierten Manifest-Eintrag {index}.")
            unchanged += 1
        else:
            new += 1
            if apply:
                Track.objects.create(
                    owner=owner, source_id=entry.source_id, source_sha256=entry.checksum, original_gpx=raw, **derived,
                    route_sample=route_geometry(derived["segments"], derived["quality_issues"]),
                )
        flagged += bool(derived["quality_issues"])
        point_count += entry.points
        byte_count += entry.size
    return new, unchanged, flagged, point_count, byte_count, sha256(manifest_raw).hexdigest()
