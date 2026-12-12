from hashlib import sha256
from uuid import uuid4

from django.conf import settings
from django.db import models

from .db import EntryVersion


def normalize_line_endings(value):
    return value.replace("\r\n", "\n").replace("\r", "\n")


class Dish(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.TextField(max_length=2000)
    name_key = models.CharField(max_length=64, editable=False)
    recipe = models.TextField(blank=True)
    photo = models.BinaryField(null=True, blank=True)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "name_key"], name="lunch_dish_owner_name"),
        ]

    @staticmethod
    def normalize_name(name):
        return normalize_line_endings(name).strip().casefold()

    @classmethod
    def key_for_name(cls, name):
        # A long UTF-8 name may exceed PostgreSQL's index entry size limit.
        return sha256(cls.normalize_name(name).encode("utf-8")).hexdigest()

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        if update_fields is None or "name" in update_fields:
            self.name = normalize_line_endings(self.name).strip()
            self.name_key = self.key_for_name(self.name)
            if update_fields is not None:
                kwargs["update_fields"] = {*update_fields, "name_key"}
        return super().save(*args, **kwargs)


class LunchEntry(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    date = models.DateField()
    meal = models.TextField(max_length=2000)
    comment = models.TextField(max_length=2000, blank=True)
    dish = models.ForeignKey(Dish, on_delete=models.SET_NULL, null=True, blank=True)
    photo = models.BinaryField(null=True, blank=True)
    version = models.UUIDField(default=uuid4, db_default=EntryVersion(), editable=False)

    class Meta:
        ordering = ["-date"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "date"], name="lunch_entry_owner_date"),
        ]


class MobileDevice(models.Model):
    account = models.ForeignKey("accounts.Account", on_delete=models.CASCADE)
    account_epoch = models.PositiveBigIntegerField()
    code_digest = models.CharField(max_length=64, unique=True, null=True)
    expires_at = models.DateTimeField()
    token_digest = models.CharField(max_length=64, unique=True, null=True)
    paired_at = models.DateTimeField(null=True)


class MobileWrite(models.Model):
    device = models.ForeignKey(MobileDevice, on_delete=models.CASCADE)
    request_id = models.UUIDField()
    digest = models.CharField(max_length=64)
    version = models.UUIDField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["device", "request_id"], name="lunch_mobile_write_device_request"),
        ]
