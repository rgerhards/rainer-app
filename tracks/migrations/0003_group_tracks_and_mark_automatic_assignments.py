from django.db import migrations, models

from tracks.route_sample_v1 import route_geometry


def backfill_route_samples(apps, schema_editor):
    tracks = apps.get_model("tracks", "Track").objects.using(schema_editor.connection.alias)
    # Keep GPX blobs outside the query and bound the read/write batches.
    cursor = 0
    while batch := list(tracks.filter(pk__gt=cursor).only("segments", "quality_issues").order_by("pk")[:25]):
        samples = []
        for track in batch:
            track.route_sample = route_geometry(track.segments, track.quality_issues)
            if track.route_sample:
                samples.append(track)
        tracks.bulk_update(samples, ["route_sample"])
        cursor = batch[-1].pk


class Migration(migrations.Migration):
    dependencies = [("tracks", "0002_trackvacationassignment")]

    operations = [
        migrations.AddField(
            model_name="track",
            name="route_sample",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="trackvacationassignment",
            name="automatic",
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(backfill_route_samples, migrations.RunPython.noop),
    ]
