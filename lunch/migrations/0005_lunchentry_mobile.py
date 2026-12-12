import uuid

import django.db.models.deletion
from django.db import migrations, models

from lunch.db import EntryVersion


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_securitykey_backup_eligible"),
        ("lunch", "0004_seed_dishes"),
    ]

    operations = [
        migrations.AddField(
            model_name="lunchentry",
            name="photo",
            field=models.BinaryField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="lunchentry",
            name="version",
            field=models.UUIDField(default=uuid.uuid4, db_default=EntryVersion(), editable=False),
        ),
        migrations.CreateModel(
            name="MobileDevice",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("account_epoch", models.PositiveBigIntegerField()),
                ("code_digest", models.CharField(max_length=64, null=True, unique=True)),
                ("expires_at", models.DateTimeField()),
                ("token_digest", models.CharField(max_length=64, null=True, unique=True)),
                ("paired_at", models.DateTimeField(null=True)),
                ("account", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="accounts.account")),
            ],
        ),
        migrations.CreateModel(
            name="MobileWrite",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("request_id", models.UUIDField()),
                ("digest", models.CharField(max_length=64)),
                ("version", models.UUIDField(null=True)),
                ("device", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="lunch.mobiledevice")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("device", "request_id"), name="lunch_mobile_write_device_request"),
                ],
            },
        ),
    ]
