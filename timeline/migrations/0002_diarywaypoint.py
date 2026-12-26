import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("timeline", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="DiaryWaypoint",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("day", models.DateField()),
                ("before_point", models.UUIDField()),
                ("after_point", models.UUIDField()),
                ("latitude", models.FloatField()),
                ("longitude", models.FloatField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "indexes": [models.Index(fields=["owner", "day"], name="timeline_waypoint_day")],
                "constraints": [models.UniqueConstraint(
                    fields=("owner", "day", "before_point", "after_point"),
                    name="timeline_unique_diary_waypoint_gap",
                )],
            },
        ),
    ]
