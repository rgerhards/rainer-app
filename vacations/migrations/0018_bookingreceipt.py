import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("vacations", "0017_portfolio")]
    operations = [
        migrations.CreateModel(
            name="BookingReceipt",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("key", models.CharField(max_length=128)),
                ("digest", models.CharField(max_length=64)),
                ("draft", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="vacations.planningdraft")),
            ],
            options={"constraints": [
                models.UniqueConstraint(fields=("draft", "key"), name="unique_draft_booking"),
            ]},
        ),
    ]
