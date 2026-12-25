import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("water", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="WaterMeter",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("number", models.CharField(max_length=100, verbose_name="Zählernummer")),
                ("manufacturer", models.CharField(blank=True, max_length=100, verbose_name="Hersteller")),
                ("model", models.CharField(blank=True, max_length=100, verbose_name="Modell")),
                ("installed_at", models.DateTimeField(blank=True, null=True, verbose_name="Eingebaut am")),
                ("removed_at", models.DateTimeField(blank=True, null=True, verbose_name="Ausgebaut am")),
                ("initial_value", models.DecimalField(blank=True, decimal_places=3, max_digits=10, null=True,
                    validators=[django.core.validators.MinValueValidator(0)], verbose_name="Anfangsstand in m³")),
                ("final_value", models.DecimalField(blank=True, decimal_places=3, max_digits=10, null=True,
                    validators=[django.core.validators.MinValueValidator(0)], verbose_name="Endstand in m³")),
                ("source", models.CharField(blank=True, max_length=200, verbose_name="Quelle")),
                ("note", models.TextField(blank=True, verbose_name="Bemerkung")),
                ("photo", models.BinaryField(blank=True, null=True, verbose_name="Foto")),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                    related_name="water_meters", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["installed_at", "number"]},
        ),
        migrations.AddConstraint(
            model_name="watermeter",
            constraint=models.UniqueConstraint(fields=("owner", "number"), name="water_meter_owner_number"),
        ),
        migrations.AddConstraint(
            model_name="watermeter",
            constraint=models.CheckConstraint(
                condition=models.Q(("removed_at__isnull", True), ("installed_at__isnull", True),
                                   ("removed_at__gt", models.F("installed_at")), _connector="OR"),
                name="water_meter_positive_interval",
            ),
        ),
        migrations.AddConstraint(
            model_name="watermeter",
            constraint=models.CheckConstraint(
                condition=models.Q(("initial_value__isnull", True), ("initial_value__gte", 0), _connector="OR"),
                name="water_meter_initial_not_negative",
            ),
        ),
        migrations.AddConstraint(
            model_name="watermeter",
            constraint=models.CheckConstraint(
                condition=models.Q(("final_value__isnull", True), ("final_value__gte", 0), _connector="OR"),
                name="water_meter_final_not_negative",
            ),
        ),
        migrations.AddField(
            model_name="reading",
            name="meter",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                                    related_name="readings", to="water.watermeter"),
        ),
    ]
