from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("timeline", "0009_diarywaypoint_recorded_at")]

    operations = [
        migrations.CreateModel(
            name="DiaryScanCursor",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("last_pk", models.PositiveBigIntegerField(default=0)),
            ],
        ),
        migrations.AddField(
            model_name="movementday", name="walk_version",
            field=models.CharField(max_length=64, default="", db_default=""),
        ),
        migrations.AddField(
            model_name="movementday", name="walk_fingerprint",
            field=models.CharField(max_length=64, default="", db_default=""),
        ),
        migrations.AddField(
            model_name="movementday", name="walk_geometry",
            field=models.JSONField(default=dict, db_default={}),
        ),
        migrations.AddField(
            model_name="movementday", name="walk_pending",
            field=models.BooleanField(default=False, db_default=False),
        ),
        migrations.AddField(
            model_name="movementday", name="walk_analyzed_at",
            field=models.DateTimeField(null=True),
        ),
        migrations.AddField(
            model_name="movementday", name="history_checked_at",
            field=models.DateTimeField(null=True),
        ),
    ]
