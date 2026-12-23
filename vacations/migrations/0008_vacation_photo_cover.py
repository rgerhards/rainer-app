from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("vacations", "0007_accommodation_profile")]

    operations = [
        migrations.AddField(
            model_name="vacationphoto",
            name="is_cover",
            field=models.BooleanField(db_default=False, default=False),
        ),
        migrations.AddConstraint(
            model_name="vacationphoto",
            constraint=models.UniqueConstraint(
                condition=models.Q(is_cover=True), fields=["vacation"], name="vacation_photo_unique_cover",
            ),
        ),
    ]
