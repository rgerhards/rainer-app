import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("timeline", "0007_flight"),
        ("vacations", "0009_vacationcomment"),
    ]

    operations = [
        migrations.AddField(
            model_name="flight",
            name="vacation",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="flights", to="vacations.vacation",
            ),
        ),
    ]
