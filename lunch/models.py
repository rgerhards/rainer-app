from django.conf import settings
from django.db import models


class LunchEntry(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    date = models.DateField()
    meal = models.TextField(max_length=2000)
    comment = models.TextField(max_length=2000, blank=True)

    class Meta:
        ordering = ["-date"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "date"], name="lunch_entry_owner_date"),
        ]
