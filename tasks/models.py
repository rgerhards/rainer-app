from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator
from django.db import models
from django.utils import timezone


class VoiceReceipt(models.Model):
    """Keep retries idempotent even after the task has been deleted."""
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    request_id = models.UUIDField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "request_id"], name="task_voice_owner_request")
        ]


class Task(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.CharField(max_length=240)
    due = models.DateField(null=True, blank=True)
    due_time = models.TimeField(null=True, blank=True)
    revisit = models.DateField(null=True, blank=True)
    revisit_time = models.TimeField(null=True, blank=True)
    remind_at = models.DateTimeField(null=True, blank=True)
    repeat_days = models.PositiveIntegerField(default=0, validators=[MaxValueValidator(36500)])
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["owner", "completed_at"], name="task_owner_completed_idx")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(due_time__isnull=True) | models.Q(due__isnull=False),
                name="task_due_time_requires_due",
            ),
            models.CheckConstraint(
                condition=models.Q(revisit_time__isnull=True) | models.Q(revisit__isnull=False),
                name="task_revisit_time_requires_date",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        if self.due_time is not None and self.due is None:
            errors["due_time"] = "Eine Uhrzeit braucht ein Fälligkeitsdatum."
        if self.revisit_time is not None and self.revisit is None:
            errors["revisit_time"] = "Eine Uhrzeit braucht ein Wiedervorlagedatum."
        if errors:
            raise ValidationError(errors)


class Notification(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.CharField(max_length=240)
    source = models.CharField(max_length=80, default="manual")
    area = models.CharField(max_length=80, default="private")
    at = models.DateTimeField(default=timezone.now)
    expires = models.DateTimeField(null=True, blank=True)
    task = models.ForeignKey(Task, on_delete=models.CASCADE, null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True, db_index=True)
    version = models.UUIDField(default=uuid4, editable=False)

    class Meta:
        indexes = [models.Index(fields=["owner", "at", "id"], name="task_note_owner_at_idx")]
        constraints = [models.UniqueConstraint(fields=["task"], name="task_single_reminder")]

class VoiceDebugConsent(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    generation = models.UUIDField(default=uuid4, editable=False)


class VoiceDebugRecord(models.Model):
    consent = models.ForeignKey(VoiceDebugConsent, on_delete=models.CASCADE)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    encrypted_data = models.BinaryField()
