from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("timeline", "0008_flight_vacation")]

    operations = [
        migrations.AddField(
            model_name="diarywaypoint",
            name="recorded_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name="diarywaypoint",
            constraint=models.UniqueConstraint(
                fields=["owner", "day", "before_point", "after_point", "recorded_at"],
                name="timeline_unique_waypoint_time",
            ),
        ),
    ]
