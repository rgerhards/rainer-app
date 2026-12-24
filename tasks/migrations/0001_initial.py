import uuid

import django.core.validators
import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL)]

    operations = [
        migrations.CreateModel(
            name="Task",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=240)),
                ("due", models.DateField(blank=True, null=True)),
                ("revisit", models.DateField(blank=True, null=True)),
                ("remind_at", models.DateTimeField(blank=True, null=True)),
                ("repeat_days", models.PositiveIntegerField(
                    default=0, validators=[django.core.validators.MaxValueValidator(36500)],
                )),
                ("completed_at", models.DateTimeField(blank=True, null=True)),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                            to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "indexes": [models.Index(fields=["owner", "completed_at"], name="task_owner_completed_idx")],
            },
        ),
        migrations.CreateModel(
            name="Notification",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=240)),
                ("source", models.CharField(default="manual", max_length=80)),
                ("area", models.CharField(default="private", max_length=80)),
                ("at", models.DateTimeField(default=django.utils.timezone.now)),
                ("expires", models.DateTimeField(blank=True, null=True)),
                ("read_at", models.DateTimeField(blank=True, null=True)),
                ("version", models.UUIDField(default=uuid.uuid4, editable=False)),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                            to=settings.AUTH_USER_MODEL)),
                ("task", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                           to="tasks.task")),
            ],
            options={
                "indexes": [models.Index(fields=["owner", "at", "id"], name="task_note_owner_at_idx")],
                "constraints": [models.UniqueConstraint(fields=["task"], name="task_single_reminder")],
            },
        ),
    ]
