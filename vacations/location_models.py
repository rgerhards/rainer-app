from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver


class VacationLocationShare(models.Model):
    vacation = models.ForeignKey("vacations.Vacation", on_delete=models.CASCADE, related_name="location_shares")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    time_zone = models.CharField(max_length=100)
    version = models.PositiveIntegerField(default=1)
    # Ordered references to confirmed source fixes, never copies of coordinates.
    segments = models.JSONField(default=list)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["vacation", "owner", "recipient"], name="vacation_location_recipient"),
            models.CheckConstraint(condition=~Q(owner=F("recipient")), name="vacation_location_no_self_share"),
            models.CheckConstraint(condition=Q(starts_at__lt=F("ends_at")), name="vacation_location_valid_window"),
        ]


class VacationLocationDay(models.Model):
    share = models.ForeignKey(VacationLocationShare, on_delete=models.CASCADE, related_name="days")
    day = models.DateField()

    class Meta:
        ordering = ["day"]
        constraints = [
            models.UniqueConstraint(fields=["share", "day"], name="vacation_location_unique_day"),
        ]


@receiver(post_save, sender="vacations.Vacation")
def crop_location_shares_on_date_change(sender, instance, raw, created, using, update_fields, **kwargs):
    if not raw and not created and (update_fields is None or {"start_date", "end_date"} & update_fields):
        from .location_access import crop_location_shares

        # A deferred field or a field omitted from update_fields can differ from storage.
        vacation = sender.objects.using(using).only("start_date", "end_date").get(pk=instance.pk)
        crop_location_shares(vacation, using)


@receiver(post_delete, sender="vacations.VacationShare")
def remove_departed_member_location_shares(sender, instance, using, **kwargs):
    from .location_access import revoke_member_location_shares

    revoke_member_location_shares(instance.vacation_id, instance.recipient_id, using=using)
