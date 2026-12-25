from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("timeline", "0005_diarywaypoint_position")]

    operations = [
        migrations.AddField(
            model_name="movementday",
            name="algorithm_version",
            field=models.PositiveIntegerField(default=0, db_default=0),
        ),
    ]
