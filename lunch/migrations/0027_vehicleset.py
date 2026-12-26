import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_securitykey_backup_eligible"),
        ("lunch", "0026_powerevent_bluetooth"),
    ]

    operations = [
        migrations.CreateModel(
            name="VehicleSet",
            fields=[
                (
                    "account",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        primary_key=True,
                        serialize=False,
                        to="accounts.account",
                    ),
                ),
                ("revision", models.PositiveBigIntegerField(default=0)),
                ("vehicles", models.JSONField(default=list)),
            ],
        ),
    ]
