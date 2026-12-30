import django.core.validators
import django.db.models.deletion
from django.db import migrations, models
from django.db.models import F, Q


class Migration(migrations.Migration):
    dependencies = [
        ("vacations", "0015_alter_atlasentry_kind"),
    ]

    operations = [
        migrations.CreateModel(
            name="Itinerary",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("flight", models.BooleanField("Reiseart", default=False)),
                ("roundtrip", models.BooleanField("Rundreise", default=False)),
                ("goal", models.CharField("Reiseziel in Kürze", max_length=250, blank=True)),
                ("preferences", models.TextField("Vorlieben und Wünsche", max_length=5000, blank=True)),
                ("start_date", models.DateField("Reisebeginn", null=True, blank=True)),
                ("end_date", models.DateField("Reiseende", null=True, blank=True)),
                ("arrival_place", models.CharField("Ankunftsort", max_length=200, blank=True)),
                ("departure_place", models.CharField("Abreiseort", max_length=200, blank=True)),
                ("arrival_flight_number", models.CharField("Flugnummer der Anreise", max_length=40, blank=True)),
                ("departure_flight_number", models.CharField("Flugnummer der Abreise", max_length=40, blank=True)),
                ("arrival_details", models.TextField("Details zur Anreise", max_length=2000, blank=True)),
                ("departure_details", models.TextField("Details zur Abreise", max_length=2000, blank=True)),
                (
                    "draft",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="itinerary",
                        to="vacations.planningdraft",
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=Q(start_date__isnull=True) | Q(end_date__isnull=True) | Q(end_date__gte=F("start_date")),
                        name="itinerary_valid_date_range",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="Stage",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField("Station", max_length=200)),
                ("position", models.PositiveIntegerField("Reihenfolge", default=0, blank=True)),
                ("day", models.DateField("Geplant für", null=True, blank=True)),
                ("time", models.TimeField("Uhrzeit", null=True, blank=True)),
                (
                    "latitude",
                    models.DecimalField(
                        "Breitengrad", max_digits=8, decimal_places=6, null=True, blank=True,
                        validators=[django.core.validators.MinValueValidator(-90),
                                    django.core.validators.MaxValueValidator(90)],
                    ),
                ),
                (
                    "longitude",
                    models.DecimalField(
                        "Längengrad", max_digits=9, decimal_places=6, null=True, blank=True,
                        validators=[django.core.validators.MinValueValidator(-180),
                                    django.core.validators.MaxValueValidator(180)],
                    ),
                ),
                ("lodging", models.CharField("Unterkunft", max_length=200, blank=True)),
                ("check_in", models.DateField("Anreise zur Unterkunft", null=True, blank=True)),
                ("check_out", models.DateField("Abreise von der Unterkunft", null=True, blank=True)),
                ("notes", models.TextField("Notizen", max_length=5000, blank=True)),
                (
                    "link",
                    models.URLField(
                        "Link", max_length=1500, blank=True,
                        validators=[django.core.validators.URLValidator(schemes=["http", "https"])],
                    ),
                ),
                (
                    "draft",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="stages",
                        to="vacations.planningdraft",
                    ),
                ),
            ],
            options={
                "ordering": ["position", "pk"],
                "constraints": [
                    models.CheckConstraint(
                        condition=Q(time__isnull=True) | Q(day__isnull=False),
                        name="stage_time_requires_day",
                    ),
                    models.CheckConstraint(
                        condition=Q(latitude__isnull=True, longitude__isnull=True)
                        | Q(latitude__isnull=False, longitude__isnull=False,
                            latitude__range=(-90, 90), longitude__range=(-180, 180)),
                        name="stage_valid_coordinates",
                    ),
                    models.CheckConstraint(
                        condition=Q(check_in__isnull=True) | Q(check_out__isnull=True) | Q(check_out__gt=F("check_in")),
                        name="stage_valid_lodging_dates",
                    ),
                ],
            },
        ),
    ]
