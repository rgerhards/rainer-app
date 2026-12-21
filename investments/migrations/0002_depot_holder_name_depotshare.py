import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("investments", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="depot",
            name="holder_name",
            field=models.CharField(blank=True, db_default="", max_length=160, verbose_name="Depotinhaber"),
        ),
        migrations.CreateModel(
            name="DepotShare",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("depot", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                            related_name="shares", to="investments.depot")),
                ("recipient", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                                related_name="received_depot_shares", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("depot", "recipient"), name="investments_share_depot_recipient"),
                ],
            },
        ),
    ]
