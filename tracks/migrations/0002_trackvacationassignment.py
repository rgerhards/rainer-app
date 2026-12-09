import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("tracks", "0001_initial"),
        ("vacations", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="TrackVacationAssignment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("reviewed_at", models.DateTimeField(auto_now=True)),
                (
                    "track",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="vacation_assignment",
                        to="tracks.track",
                    ),
                ),
                (
                    "vacation",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="track_assignments",
                        to="vacations.vacation",
                    ),
                ),
            ],
        ),
    ]
