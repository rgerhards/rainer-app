from django.core.validators import MaxValueValidator, MinValueValidator, URLValidator
from django.db import models
from django.db.models import F, Q


class Itinerary(models.Model):
    draft = models.OneToOneField("PlanningDraft", on_delete=models.CASCADE, related_name="itinerary")
    flight = models.BooleanField("Reiseart", default=False)
    roundtrip = models.BooleanField("Rundreise", default=False)
    goal = models.CharField("Reiseziel in Kürze", max_length=250, blank=True)
    preferences = models.TextField("Vorlieben und Wünsche", max_length=5000, blank=True)
    start_date = models.DateField("Reisebeginn", null=True, blank=True)
    end_date = models.DateField("Reiseende", null=True, blank=True)
    arrival_place = models.CharField("Ankunftsort", max_length=200, blank=True)
    departure_place = models.CharField("Abreiseort", max_length=200, blank=True)
    arrival_flight_number = models.CharField("Flugnummer der Anreise", max_length=40, blank=True)
    departure_flight_number = models.CharField("Flugnummer der Abreise", max_length=40, blank=True)
    arrival_details = models.TextField("Details zur Anreise", max_length=2000, blank=True)
    departure_details = models.TextField("Details zur Abreise", max_length=2000, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(start_date__isnull=True) | Q(end_date__isnull=True) | Q(end_date__gte=F("start_date")),
                name="itinerary_valid_date_range",
            ),
        ]

    def gaps(self, stages, *, include_vacation_stays=False):
        """Return each uncovered interval as arrival and departure dates."""
        start, end = self.start_date, self.end_date
        if not start or not end or start >= end:
            return []

        intervals = [
            (stage.check_in, stage.check_out)
            for stage in stages
            if stage.lodging and stage.check_in and stage.check_out
        ]
        if include_vacation_stays and self.draft.vacation_id:
            from .models import LodgingInvoice

            owner_id = self.draft.space.owner_id
            intervals.extend(
                LodgingInvoice.objects.filter(
                    stay__vacation_id=self.draft.vacation_id,
                    stay__vacation__source__owner_id=owner_id,
                    stay__accommodation__owner_id=owner_id,
                    arrival__lt=end,
                    departure__gt=start,
                ).values_list("arrival", "departure")
            )

        gaps = []
        cursor = start
        for check_in, check_out in sorted(intervals):
            if check_in >= end:
                break
            if check_out <= max(cursor, check_in):
                continue
            if check_in > cursor:
                gaps.append((cursor, check_in))
            cursor = min(check_out, end)
            if cursor == end:
                break
        if cursor < end:
            gaps.append((cursor, end))
        return gaps


class Stage(models.Model):
    draft = models.ForeignKey("PlanningDraft", on_delete=models.CASCADE, related_name="stages")
    title = models.CharField("Station", max_length=200)
    position = models.PositiveIntegerField("Reihenfolge", default=0, blank=True)
    day = models.DateField("Geplant für", null=True, blank=True)
    time = models.TimeField("Uhrzeit", null=True, blank=True)
    latitude = models.DecimalField(
        "Breitengrad", max_digits=8, decimal_places=6, null=True, blank=True,
        validators=[MinValueValidator(-90), MaxValueValidator(90)],
    )
    longitude = models.DecimalField(
        "Längengrad", max_digits=9, decimal_places=6, null=True, blank=True,
        validators=[MinValueValidator(-180), MaxValueValidator(180)],
    )
    lodging = models.CharField("Unterkunft", max_length=200, blank=True)
    check_in = models.DateField("Anreise zur Unterkunft", null=True, blank=True)
    check_out = models.DateField("Abreise von der Unterkunft", null=True, blank=True)
    notes = models.TextField("Notizen", max_length=5000, blank=True)
    link = models.URLField("Link", max_length=1500, blank=True, validators=[URLValidator(schemes=["http", "https"])])

    class Meta:
        ordering = ["position", "pk"]
        constraints = [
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
        ]

    def __str__(self):
        return self.title
