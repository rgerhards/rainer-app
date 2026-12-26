import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_securitykey_backup_eligible"),
        ("lunch", "0010_locationmeasurement"),
    ]

    operations = [
        migrations.CreateModel(
            name="LocationRest",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("rest_id", models.UUIDField()),
                ("session_id", models.UUIDField()),
                ("started_at", models.DateTimeField()),
                ("ended_at", models.DateTimeField()),
                ("before_id", models.UUIDField(blank=True, null=True)),
                ("after_id", models.UUIDField(blank=True, null=True)),
                ("battery_start", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("battery_end", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("plugged_start", models.BooleanField(blank=True, null=True)),
                ("plugged_end", models.BooleanField(blank=True, null=True)),
                ("sensor", models.CharField(choices=[("stationary_motion", "Stationary Motion")], max_length=17)),
                ("reason", models.CharField(choices=[
                    ("motion", "Motion"), ("stop", "Stop"), ("disabled", "Disabled"), ("interrupted", "Interrupted"),
                ], max_length=11)),
                ("interval_s", models.PositiveIntegerField()),
                ("account", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="accounts.account")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("account", "rest_id"), name="lunch_rest_account_id"),
                    models.CheckConstraint(
                        condition=models.Q(ended_at__gte=models.F("started_at")), name="lunch_rest_end_after_start",
                    ),
                ],
                "indexes": [
                    models.Index(fields=["account", "started_at"], name="lunch_rest_account_start"),
                    models.Index(fields=["account", "ended_at"], name="lunch_rest_account_end"),
                ],
            },
        ),
    ]
