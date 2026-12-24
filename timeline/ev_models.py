"""Shared public charger directory and one private snapshot per account."""

from django.db import models


class ChargingSite(models.Model):
    # A row is a charging installation. Neighbouring installations are grouped
    # only at planning time, preserving provider/road/direction distinctions.
    source_id = models.CharField(max_length=80, primary_key=True)
    operator = models.CharField(max_length=256)
    street = models.CharField(max_length=256)
    postcode = models.CharField(max_length=12, db_index=True)
    city = models.CharField(max_length=160, db_index=True)
    latitude = models.FloatField(db_index=True)
    longitude = models.FloatField(db_index=True)
    points = models.JSONField()
    data_date = models.DateField()


class DrivePlan(models.Model):
    owner = models.OneToOneField("accounts.Account", on_delete=models.CASCADE)
    payload = models.JSONField()
    motorway_access = models.JSONField(default=dict, db_default={})
    updated_at = models.DateTimeField(auto_now=True)
