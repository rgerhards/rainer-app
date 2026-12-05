import django.db.models.deletion
from django.db import migrations, models


ERRORS = [
    ("config", "Google Health ist auf dem Server nicht vollständig eingerichtet."),
    ("token", "Der Zugriff ist abgelaufen oder wurde widerrufen. Bitte erneut verbinden."),
    ("not_linked", "Melde dich zuerst mit diesem Konto in der Google-Health-App an "
                   "oder übertrage dein bisheriges Fitbit-Konto zu Google. "
                   "Verbinde den Zugang danach erneut."),
    ("access", "Google Health verweigert den Lesezugriff. Bitte API und Freigabe prüfen."),
    ("network", "Google Health ist vorübergehend nicht erreichbar. Bitte erneut versuchen."),
    ("rate_limit", "Google Health hat zu viele Anfragen erhalten. Der Abruf wird später fortgesetzt."),
    ("response", "Google Health hat unerwartete Messdaten zurückgegeben."),
    ("limit", "Der Abruf hat sein Zeit- oder Seitenlimit erreicht. Bitte erneut versuchen."),
    ("page_token", "Die Google-Abrufseite ist abgelaufen. Das Zeitfenster wird erneut abgefragt."),
    ("window_size", "Zeitfenster blockiert. Google Health hat zu viele Seiten geliefert."),
    ("page_blocked", "Zeitfenster blockiert. Google hat die Fortsetzung wiederholt abgelehnt."),
]


class Migration(migrations.Migration):
    dependencies = [("health", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="googlehealthauthorization", name="archive_consent",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="googlehealthconnection", name="archive_authorized",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="googlehealthconnection", name="encrypted_archive_key",
            field=models.BinaryField(null=True),
        ),
        migrations.AddField(
            model_name="googlehealthconnection", name="retry_at",
            field=models.DateTimeField(null=True),
        ),
        migrations.AlterField(
            model_name="googlehealthconnection", name="last_error",
            field=models.CharField(blank=True, choices=ERRORS, max_length=20),
        ),
        migrations.CreateModel(
            name="ArchiveStream",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(max_length=32)),
                ("fresh_until", models.DateField(null=True)),
                ("history_before", models.DateField(null=True)),
                ("window_start", models.DateField(null=True)),
                ("window_end", models.DateField(null=True)),
                ("window_backfill", models.BooleanField(default=False)),
                ("prefer_history", models.BooleanField(default=False)),
                ("encrypted_page_token", models.BinaryField(null=True)),
                ("page_number", models.PositiveIntegerField(default=0)),
                ("window_restarts", models.PositiveIntegerField(default=0)),
                ("last_attempted_at", models.DateTimeField(null=True)),
                ("last_succeeded_at", models.DateTimeField(null=True)),
                ("last_fresh_at", models.DateTimeField(null=True)),
                ("last_error", models.CharField(blank=True, choices=ERRORS, max_length=20)),
                ("connection", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                                 to="health.googlehealthconnection")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("connection", "kind"), name="health_archive_stream"),
                ],
            },
        ),
        migrations.CreateModel(
            name="ArchiveMeasurement",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("source_key", models.CharField(max_length=64)),
                ("day_key", models.CharField(max_length=64)),
                ("encrypted_payload", models.BinaryField()),
                ("stream", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="health.archivestream")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("stream", "source_key"), name="health_archive_source"),
                ],
                "indexes": [models.Index(fields=["stream", "day_key", "id"], name="health_archive_day")],
            },
        ),
    ]
