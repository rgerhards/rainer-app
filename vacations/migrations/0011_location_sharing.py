from django.conf import settings
from django.db import migrations, models
from django.db.models import F, Q
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("vacations", "0010_trip_sharing"),
    ]

    operations = [
        migrations.CreateModel(
            name="VacationLocationShare",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("starts_at", models.DateTimeField()),
                ("ends_at", models.DateTimeField()),
                ("time_zone", models.CharField(max_length=100)),
                ("version", models.PositiveIntegerField(default=1)),
                ("segments", models.JSONField(default=list)),
                ("owner", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="+", to=settings.AUTH_USER_MODEL,
                )),
                ("recipient", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="+", to=settings.AUTH_USER_MODEL,
                )),
                ("vacation", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="location_shares", to="vacations.vacation",
                )),
            ],
            options={"constraints": [
                models.UniqueConstraint(fields=("vacation", "owner", "recipient"), name="vacation_location_recipient"),
                models.CheckConstraint(condition=~Q(owner=F("recipient")), name="vacation_location_no_self_share"),
                models.CheckConstraint(condition=Q(starts_at__lt=F("ends_at")), name="vacation_location_valid_window"),
            ]},
        ),
        migrations.CreateModel(
            name="VacationLocationDay",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("day", models.DateField()),
                ("share", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="days",
                    to="vacations.vacationlocationshare",
                )),
            ],
            options={"ordering": ["day"], "constraints": [
                models.UniqueConstraint(fields=("share", "day"), name="vacation_location_unique_day"),
            ]},
        ),
    ]
