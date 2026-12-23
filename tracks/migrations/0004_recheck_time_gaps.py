from django.db import migrations


def refresh_gaps(apps, schema_editor):
    from tracks.gpx import analyze

    tracks = apps.get_model("tracks", "Track").objects.using(schema_editor.connection.alias)
    # The stored list contains at most eight examples. Recheck all original points.
    flagged = tracks.filter(quality_issues__has_key="time_gap", analysis_version=1)
    for track in flagged.only("original_gpx", "quality_issues").order_by("pk").iterator(chunk_size=4):
        issues = track.quality_issues
        gap = analyze(bytes(track.original_gpx))["quality_issues"].get("time_gap")
        if gap:
            issues["time_gap"] = gap
        else:
            issues.pop("time_gap")
        tracks.filter(pk=track.pk).update(quality_issues=issues, analysis_version=2)


class Migration(migrations.Migration):
    dependencies = [("tracks", "0003_group_tracks_and_mark_automatic_assignments")]
    operations = [migrations.RunPython(refresh_gaps, migrations.RunPython.noop)]
