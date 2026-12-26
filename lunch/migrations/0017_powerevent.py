import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("lunch", "0016_locationmeasurement_doze"),
    ]

    operations = [
        migrations.CreateModel(
            name="PowerEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("event_id", models.UUIDField()),
                ("session_id", models.UUIDField()),
                ("recorded_at", models.DateTimeField()),
                ("kind", models.CharField(choices=[
                    ("start", "Start"),
                    ("stop", "Stop"),
                    ("screen_on", "Screen On"),
                    ("screen_off", "Screen Off"),
                    ("user_present", "User Present"),
                    ("light_changed", "Light Changed"),
                    ("deep_changed", "Deep Changed"),
                    ("saver_changed", "Saver Changed"),
                    ("power_connected", "Power Connected"),
                    ("power_disconnected", "Power Disconnected"),
                    ("motion", "Motion"),
                    ("test_on", "Test On"),
                    ("test_off", "Test Off"),
                    ("sample_start", "Sample Start"),
                    ("sample_end", "Sample End"),
                ], max_length=18)),
                ("elapsed_ms", models.PositiveBigIntegerField()),
                ("light_idle", models.BooleanField(blank=True, null=True)),
                ("deep_idle", models.BooleanField()),
                ("interactive", models.BooleanField()),
                ("locked", models.BooleanField()),
                ("power_save", models.BooleanField()),
                ("battery", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("plugged", models.BooleanField(blank=True, null=True)),
                ("home_test", models.BooleanField()),
                ("account", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="accounts.account")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("account", "event_id"), name="lunch_power_event_account_id"),
                ],
                "indexes": [
                    models.Index(fields=["account", "recorded_at"], name="lunch_power_event_account_time"),
                ],
            },
        ),
    ]
