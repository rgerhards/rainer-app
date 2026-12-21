from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("vacations", "0003_vacation_world_map")]

    operations = [
        migrations.AddField(
            model_name="vacationsource",
            name="manual",
            field=models.BooleanField(default=False, db_default=False),
        ),
        migrations.AddField(
            model_name="vacation",
            name="hotel",
            field=models.CharField(blank=True, max_length=160, db_default=""),
        ),
    ]
