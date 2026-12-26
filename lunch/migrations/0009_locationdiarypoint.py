import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_securitykey_backup_eligible"),
        ("lunch", "0008_merge_recipe_import_dish_rollback_defaults"),
    ]

    operations = [
        migrations.CreateModel(
            name="LocationDiaryPoint",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("point_id", models.UUIDField()),
                ("session_id", models.UUIDField(blank=True, null=True)),
                ("missed", models.BooleanField(default=False)),
                ("recorded_at", models.DateTimeField()),
                ("latitude", models.FloatField()),
                ("longitude", models.FloatField()),
                ("accuracy", models.FloatField()),
                ("account", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="accounts.account")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("account", "point_id"), name="lunch_diary_account_point"),
                ],
                "indexes": [
                    models.Index(fields=["account", "recorded_at"], name="lunch_diary_account_time"),
                ],
            },
        ),
    ]
