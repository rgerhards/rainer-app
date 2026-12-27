import django.db.models.deletion
from django.db import migrations, models

import investments.models


DATE_STATUS_ERROR = (
    "Für ein geschätztes oder belegtes Datum gib ein Datum an. Wähle sonst „unbekannt“ und lass das Datum frei."
)


class Migration(migrations.Migration):
    dependencies = [("investments", "0005_marketprice")]

    operations = [
        migrations.AddField(
            model_name="asset",
            name="entry_date",
            field=models.DateField(
                blank=True, null=True, validators=[investments.models.validate_purchase_date],
                verbose_name="Einstandsdatum (optional)",
            ),
        ),
        migrations.AddField(
            model_name="asset",
            name="entry_date_status",
            field=models.CharField(
                choices=[("unknown", "unbekannt"), ("estimated", "geschätzt"), ("confirmed", "belegt")],
                db_default="unknown", default="unknown", max_length=9, verbose_name="Status des Einstandsdatums",
            ),
        ),
        migrations.AddConstraint(
            model_name="asset",
            constraint=models.CheckConstraint(
                condition=models.Q(entry_date__isnull=True, entry_date_status="unknown")
                | models.Q(entry_date__isnull=False, entry_date_status__in=["estimated", "confirmed"]),
                name="investments_asset_entry_date_status",
                violation_error_message=DATE_STATUS_ERROR,
            ),
        ),
        migrations.CreateModel(
            name="AdditionalPurchase",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("date", models.DateField(
                    blank=True, null=True, validators=[investments.models.validate_purchase_date],
                    verbose_name="Kaufdatum (optional)",
                )),
                ("date_status", models.CharField(
                    choices=[("unknown", "unbekannt"), ("estimated", "geschätzt"), ("confirmed", "belegt")],
                    db_default="unknown", default="unknown", max_length=9, verbose_name="Status des Kaufdatums",
                )),
                ("asset", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="additional_purchases",
                    to="investments.asset",
                )),
            ],
            options={
                "ordering": [models.OrderBy(models.F("date"), nulls_last=True), "pk"],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(date__isnull=True, date_status="unknown")
                        | models.Q(date__isnull=False, date_status__in=["estimated", "confirmed"]),
                        name="investments_purchase_date_status",
                        violation_error_message=DATE_STATUS_ERROR,
                    ),
                ],
            },
        ),
    ]
