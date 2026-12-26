import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("timeline", "0006_movementday_algorithm_version"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Flight",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("day", models.DateField()),
                ("origin", models.CharField(max_length=3)),
                ("destination", models.CharField(max_length=3)),
                ("number", models.CharField(max_length=16)),
                ("callsign", models.CharField(max_length=8)),
                ("registration", models.CharField(blank=True, max_length=16)),
                ("aircraft_type", models.CharField(blank=True, max_length=8)),
                ("icao", models.CharField(max_length=6)),
                ("provider", models.CharField(choices=[("adsb.lol", "adsb.lol")], max_length=32)),
                ("source_url", models.URLField(max_length=1000)),
                ("samples", models.JSONField()),
                ("started_at", models.DateTimeField()),
                ("ended_at", models.DateTimeField()),
                ("imported_at", models.DateTimeField(auto_now_add=True)),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "indexes": [models.Index(fields=["owner", "day"], name="timeline_flight_day")],
                "constraints": [
                    models.UniqueConstraint(fields=("owner", "icao", "started_at"), name="timeline_unique_flight"),
                    models.CheckConstraint(condition=models.Q(
                        ended_at__gt=models.F("started_at"),
                    ), name="timeline_flight_time"),
                ],
            },
        ),
    ]
