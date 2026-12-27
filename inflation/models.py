from django.db import models


class InflationObservation(models.Model):
    series = models.CharField(max_length=40)
    month = models.DateField()
    index_value = models.DecimalField(max_digits=12, decimal_places=4)
    yoy_percent = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    source_flag = models.CharField(max_length=32, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["series", "month"], name="inflation_series_month_unique"),
            models.CheckConstraint(condition=models.Q(month__day=1), name="inflation_month_starts_first"),
            models.CheckConstraint(condition=models.Q(index_value__gt=0), name="inflation_index_positive"),
        ]
