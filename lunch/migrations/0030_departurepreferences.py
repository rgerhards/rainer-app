import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("lunch", "0029_locationmeasurement_car_triggers"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="DeparturePreferences",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("enabled", models.BooleanField(default=True)),
                ("duration_minutes", models.PositiveSmallIntegerField(default=5)),
                ("interval_seconds", models.PositiveSmallIntegerField(choices=[
                    (30, "30 Sekunden"), (45, "45 Sekunden"), (60, "60 Sekunden"),
                    (90, "90 Sekunden"), (120, "120 Sekunden"),
                ], default=60)),
                ("user", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(duration_minutes__gte=1, duration_minutes__lte=15),
                        name="lunch_departure_duration_range",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(interval_seconds__in=(30, 45, 60, 90, 120)),
                        name="lunch_departure_interval_valid",
                    ),
                ],
            },
        ),
    ]
