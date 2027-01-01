import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("health", "0006_journalentry"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="googlehealthconnection",
            name="weight_write_authorized",
            field=models.BooleanField(default=False, db_default=False),
        ),
        migrations.AddField(
            model_name="googlehealthauthorization",
            name="weight_write_consent",
            field=models.BooleanField(default=False, db_default=False),
        ),
        migrations.CreateModel(
            name="CapturedWeight",
            fields=[
                ("encrypted_payload", models.BinaryField()),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("client_id", models.UUIDField()),
                ("export_state", models.CharField(
                    choices=[("pending", "Pending"), ("uncertain", "Uncertain"), ("exported", "Exported")],
                    default="pending", max_length=9,
                )),
                ("retry_at", models.DateTimeField(null=True)),
                ("google_source_key", models.CharField(blank=True, max_length=64)),
                ("export_connection", models.ForeignKey(
                    null=True, on_delete=django.db.models.deletion.SET_NULL, to="health.googlehealthconnection",
                )),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("owner", "client_id"), name="health_captured_weight_client_id"),
                ],
            },
        ),
    ]
