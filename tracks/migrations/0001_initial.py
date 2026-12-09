import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import F


class Migration(migrations.Migration):
    initial = True
    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL)]

    operations = [
        migrations.CreateModel(
            name="Track",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
                ("source_id", models.CharField(max_length=32)),
                ("source_sha256", models.CharField(max_length=64)),
                ("original_gpx", models.BinaryField()),
                ("imported_at", models.DateTimeField(auto_now_add=True)),
                ("title", models.CharField(blank=True, max_length=250)),
                ("started_at", models.DateTimeField(blank=True, null=True)),
                ("ended_at", models.DateTimeField(blank=True, null=True)),
                ("point_count", models.PositiveIntegerField()),
                ("valid_point_count", models.PositiveIntegerField()),
                ("segments", models.JSONField()),
                ("geometry_sha256", models.CharField(blank=True, max_length=64)),
                ("distance_m", models.PositiveBigIntegerField()),
                ("duration_s", models.PositiveBigIntegerField(blank=True, null=True)),
                ("ascent_m", models.PositiveIntegerField(blank=True, null=True)),
                ("descent_m", models.PositiveIntegerField(blank=True, null=True)),
                ("max_speed_kmh", models.FloatField(blank=True, null=True)),
                ("quality_issues", models.JSONField()),
                ("analysis_version", models.PositiveSmallIntegerField()),
            ],
            options={
                "ordering": [F("started_at").desc(nulls_last=True), "-pk"],
                "constraints": [
                    models.UniqueConstraint(fields=["owner", "source_id"], name="track_owner_outdooractive_id"),
                ],
                "indexes": [
                    models.Index(fields=["owner", "started_at"], name="track_owner_started_idx"),
                    models.Index(fields=["owner", "geometry_sha256"], name="track_owner_geometry_idx"),
                ],
            },
        ),
    ]
