import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_securitykey_backup_eligible"),
        ("lunch", "0009_locationdiarypoint"),
    ]

    operations = [
        migrations.CreateModel(
            name="LocationMeasurement",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("measurement_id", models.UUIDField()),
                ("session_id", models.UUIDField()),
                ("recorded_at", models.DateTimeField()),
                ("duration_ms", models.PositiveBigIntegerField()),
                ("battery", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("plugged", models.BooleanField(blank=True, null=True)),
                ("mode", models.CharField(choices=[("periodic", "Periodic"), ("live", "Live")], max_length=8)),
                ("result", models.CharField(choices=[
                    ("fix", "Fix"), ("first_fix", "First Fix"), ("timeout", "Timeout"), ("unavailable", "Unavailable"), ("cancelled", "Cancelled"),
                ], max_length=11)),
                ("point_id", models.UUIDField(blank=True, null=True)),
                ("accuracy", models.FloatField(blank=True, null=True)),
                ("interval_s", models.IntegerField()),
                ("target_m", models.IntegerField()),
                ("account", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="accounts.account")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("account", "measurement_id"), name="lunch_measurement_account_id"),
                ],
                "indexes": [
                    models.Index(fields=["account", "recorded_at"], name="lunch_measurement_account_time"),
                ],
            },
        ),
    ]
