from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = []

    operations = [
        migrations.CreateModel(
            name="InflationObservation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("series", models.CharField(max_length=40)),
                ("month", models.DateField()),
                ("index_value", models.DecimalField(decimal_places=4, max_digits=12)),
                ("yoy_percent", models.DecimalField(blank=True, decimal_places=4, max_digits=12, null=True)),
                ("source_flag", models.CharField(blank=True, default="", max_length=32)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("series", "month"), name="inflation_series_month_unique"),
                    models.CheckConstraint(condition=models.Q(month__day=1), name="inflation_month_starts_first"),
                    models.CheckConstraint(condition=models.Q(index_value__gt=0), name="inflation_index_positive"),
                ],
            },
        ),
    ]
