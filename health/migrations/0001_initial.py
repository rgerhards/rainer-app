from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True
    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL)]

    operations = [
        migrations.CreateModel(
            name="GoogleHealthConnection",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("encrypted_google_user_id", models.BinaryField()),
                ("encrypted_refresh_token", models.BinaryField()),
                ("sync_id", models.UUIDField(null=True)),
                ("last_started_at", models.DateTimeField(null=True)),
                ("last_succeeded_at", models.DateTimeField(null=True)),
                ("last_count", models.PositiveIntegerField(default=0)),
                ("last_error", models.CharField(blank=True, choices=[
                    ("config", "Google Health ist auf dem Server nicht vollständig eingerichtet."),
                    ("token", "Der Zugriff ist abgelaufen oder wurde widerrufen. Bitte erneut verbinden."),
                    ("not_linked", "Melde dich zuerst mit diesem Konto in der Google-Health-App an "
                                   "oder übertrage dein bisheriges Fitbit-Konto zu Google. "
                                   "Verbinde den Zugang danach erneut."),
                    ("access", "Google Health verweigert den Lesezugriff. Bitte API und Freigabe prüfen."),
                    ("network", "Google Health ist vorübergehend nicht erreichbar. Bitte erneut versuchen."),
                    ("response", "Google Health hat unerwartete Messdaten zurückgegeben."),
                    ("limit", "Der Abruf hat sein Zeit- oder Seitenlimit erreicht. Bitte erneut versuchen."),
                ], max_length=20)),
                ("owner", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                                              to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name="GoogleHealthAuthorization",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("session_hash", models.CharField(max_length=64)),
                ("state_hash", models.CharField(max_length=64)),
                ("encrypted_verifier", models.BinaryField()),
                ("expires_at", models.DateTimeField()),
                ("consumed", models.BooleanField(default=False)),
                ("owner", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                                              to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name="WeightMeasurement",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("source_key", models.CharField(max_length=64)),
                ("encrypted_payload", models.BinaryField()),
                ("position", models.PositiveIntegerField()),
                ("missing_once", models.BooleanField(default=False)),
                ("connection", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                                 to="health.googlehealthconnection")),
            ],
            options={
                "ordering": ["position", "pk"],
                "constraints": [
                    models.UniqueConstraint(fields=("connection", "source_key"), name="health_weight_source_key"),
                ],
                "indexes": [models.Index(fields=["connection", "position"], name="health_weight_timeline")],
            },
        ),
    ]
