import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("tracks", "0003_group_tracks_and_mark_automatic_assignments")]

    operations = [
        migrations.CreateModel(
            name="TrackEndMarker",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("end_index", models.PositiveIntegerField(blank=True, null=True)),
                ("source_sha256", models.CharField(max_length=64)),
                ("reason", models.CharField(max_length=250)),
                ("automatic", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("track", models.OneToOneField(
                    on_delete=django.db.models.deletion.CASCADE, related_name="end_marker", to="tracks.track",
                )),
            ],
        ),
    ]
