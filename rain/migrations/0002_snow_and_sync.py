import uuid

import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def fill_uids(apps, schema_editor):
    Measurement = apps.get_model("rain", "Measurement")
    for pk in Measurement.objects.filter(uid=None).values_list("pk", flat=True):
        Measurement.objects.filter(pk=pk).update(uid=uuid.uuid4())


def database_default(apps, schema_editor):
    # Während der Umschaltung und nach einem Rückwechsel legt die vorige Version Messungen ohne uid an.
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("ALTER TABLE rain_measurement ALTER COLUMN uid SET DEFAULT gen_random_uuid()")


def snow(label):
    return models.DecimalField(
        label, max_digits=4, decimal_places=1, null=True, blank=True,
        validators=[django.core.validators.MinValueValidator(0), django.core.validators.MaxValueValidator(300)],
    )


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("rain", "0001_initial"),
    ]

    operations = [
        migrations.AddField("measurement", "snow_depth", snow("Schneehöhe in cm")),
        migrations.AddField("measurement", "snow_cover",
                            models.BooleanField("Schnee liegt", default=False, db_default=False)),
        migrations.AddField("measurement", "new_snow", snow("Neuschnee in cm")),
        migrations.AddField("measurement", "version",
                            models.PositiveBigIntegerField(default=1, db_default=1, editable=False)),
        migrations.AddField("measurement", "synced_version", models.PositiveBigIntegerField(null=True, editable=False)),
        migrations.AddField("measurement", "rejected_version", models.PositiveBigIntegerField(null=True, editable=False)),
        migrations.AddField("measurement", "sync_error",
                            models.CharField(max_length=200, blank=True, default="", db_default="", editable=False)),
        migrations.AddField("measurement", "deleted",
                            models.BooleanField(default=False, db_default=False, editable=False)),
        migrations.AddField("measurement", "legacy_at", models.CharField(max_length=26, null=True, editable=False)),
        # Bestehende Messungen erhalten je eine eigene Kennung, bevor sie eindeutig sein muss.
        migrations.AddField("measurement", "uid", models.UUIDField(null=True, editable=False)),
        migrations.RunPython(fill_uids, migrations.RunPython.noop),
        migrations.AlterField("measurement", "uid",
                              models.UUIDField(default=uuid.uuid4, unique=True, editable=False)),
        migrations.RunPython(database_default, migrations.RunPython.noop),
        migrations.RemoveConstraint("measurement", "rain_owner_measured_at"),
        migrations.AddConstraint("measurement", models.UniqueConstraint(
            condition=models.Q(("deleted", False)), fields=("owner", "measured_at"),
            name="rain_owner_measured_at_active")),
        migrations.AddConstraint("measurement", models.UniqueConstraint(
            fields=("owner", "legacy_at"), name="rain_owner_legacy_at")),
        migrations.CreateModel(
            name="SyncState",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("blocked", models.BooleanField(default=False)),
                ("error", models.CharField(blank=True, max_length=200)),
                ("succeeded_at", models.DateTimeField(null=True)),
                ("owner", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                                               related_name="rain_sync_state", to=settings.AUTH_USER_MODEL)),
            ],
        ),
    ]
