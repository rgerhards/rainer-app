from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("purchases", "0011_receipt_vacation_comment_sport_woell")]

    operations = [
        migrations.AddField(
            model_name="receipt",
            name="is_warranty",
            field=models.BooleanField(default=False, db_default=False),
        ),
    ]
