from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("timeline", "0004_driveplan_motorway_access")]
    operations = [
        migrations.AddField(
            model_name="diarywaypoint", name="position", field=models.PositiveIntegerField(default=0, db_default=0),
        ),
        migrations.RemoveConstraint(
            model_name="diarywaypoint", name="timeline_unique_diary_waypoint_gap",
        ),
        migrations.AddConstraint(
            model_name="diarywaypoint",
            constraint=models.UniqueConstraint(
                fields=["owner", "day", "before_point", "after_point", "position"],
                name="timeline_unique_waypoint_position",
            ),
        ),
    ]
