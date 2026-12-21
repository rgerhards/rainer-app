import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import F, Q


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("vacations", "0004_manual_vacations"),
    ]

    operations = [
        migrations.CreateModel(
            name="Accommodation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=180)),
                ("location", models.CharField(blank=True, max_length=200)),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "ordering": ["name", "location", "pk"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("owner", "name", "location"), name="accommodation_unique_owner_place",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="Stay",
            fields=[
                ("apartment", models.CharField(blank=True, max_length=160)),
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("vacation", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="stays", to="vacations.vacation",
                )),
                ("accommodation", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="stays", to="vacations.accommodation",
                )),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=("vacation", "accommodation", "apartment"), name="stay_unique_unit",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="LodgingInvoice",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("stay", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="invoices", to="vacations.stay",
                )),
                ("scan", models.BinaryField(editable=False)),
                ("filename", models.CharField(max_length=255)),
                ("checksum", models.CharField(
                    max_length=64, validators=[
                        django.core.validators.RegexValidator(r"\A[0-9a-f]{64}\Z", "Ungültige SHA-256-Prüfsumme."),
                    ],
                )),
                ("text", models.TextField(blank=True)),
                ("arrival", models.DateField()),
                ("departure", models.DateField()),
                ("total", models.DecimalField(decimal_places=2, max_digits=12)),
                ("lodging_amount", models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ("currency", models.CharField(
                    default="EUR", max_length=3, validators=[
                        django.core.validators.RegexValidator(r"\A[A-Z]{3}\Z", "Drei Großbuchstaben eingeben."),
                    ],
                )),
                ("reference", models.CharField(blank=True, max_length=120)),
            ],
            options={
                "ordering": ["-arrival", "-pk"],
                "constraints": [
                    models.UniqueConstraint(fields=("stay", "checksum"), name="invoice_unique_stay_checksum"),
                    models.CheckConstraint(
                        condition=Q(departure__gt=F("arrival")), name="invoice_valid_date_range",
                    ),
                    models.CheckConstraint(condition=Q(total__gte=0), name="invoice_nonnegative_total"),
                    models.CheckConstraint(
                        condition=Q(lodging_amount__isnull=True)
                        | Q(lodging_amount__gte=0, lodging_amount__lte=F("total")),
                        name="invoice_valid_lodging_amount",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="InvoiceItem",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("invoice", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="items", to="vacations.lodginginvoice",
                )),
                ("description", models.CharField(max_length=250)),
                ("category", models.CharField(
                    choices=[
                        ("tax", "Kurtaxe"), ("breakfast", "Frühstück"), ("cleaning", "Endreinigung"),
                        ("parking", "Parkplatz"), ("other", "Sonstiges"),
                    ],
                    max_length=12,
                )),
                ("amount", models.DecimalField(decimal_places=2, max_digits=12)),
                ("quantity", models.DecimalField(decimal_places=3, max_digits=10)),
                ("unit", models.CharField(
                    choices=[
                        ("person_night", "Person und Nacht"), ("night", "Nacht"), ("person", "Person"),
                        ("stay", "Aufenthalt"), ("piece", "Stück"),
                    ],
                    max_length=12,
                )),
            ],
            options={
                "ordering": ["pk"],
                "constraints": [
                    models.CheckConstraint(condition=Q(quantity__gt=0), name="invoice_item_positive_quantity"),
                ],
            },
        ),
    ]
