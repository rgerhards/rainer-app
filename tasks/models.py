from uuid import uuid4

from django.conf import settings
from django.core.validators import MaxValueValidator
from django.db import models
from django.utils import timezone


class Task(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.CharField(max_length=240)
    due = models.DateField(null=True, blank=True)
    revisit = models.DateField(null=True, blank=True)
    remind_at = models.DateTimeField(null=True, blank=True)
    repeat_days = models.PositiveIntegerField(default=0, validators=[MaxValueValidator(36500)])
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["owner", "completed_at"], name="task_owner_completed_idx")]


class Notification(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.CharField(max_length=240)
    source = models.CharField(max_length=80, default="manual")
    area = models.CharField(max_length=80, default="private")
    at = models.DateTimeField(default=timezone.now)
    expires = models.DateTimeField(null=True, blank=True)
    task = models.ForeignKey(Task, on_delete=models.CASCADE, null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    version = models.UUIDField(default=uuid4, editable=False)

    class Meta:
        indexes = [models.Index(fields=["owner", "at", "id"], name="task_note_owner_at_idx")]
        constraints = [models.UniqueConstraint(fields=["task"], name="task_single_reminder")]
