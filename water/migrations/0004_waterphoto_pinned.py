from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("water", "0003_waterphoto")]
    operations = [
        migrations.AddField(
            model_name="waterphoto", name="pinned",
            field=models.BooleanField(default=False, db_default=False),
        ),
    ]
