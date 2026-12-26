import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("vacations", "0008_vacation_photo_cover")]

    operations = [
        migrations.CreateModel(
            name="VacationComment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("day", models.DateField(blank=True, null=True)),
                ("text", models.TextField(max_length=5000)),
                ("vacation", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                               related_name="comments", to="vacations.vacation")),
            ],
        ),
    ]
