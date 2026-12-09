from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("lunch", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="lunchentry",
            name="comment",
            field=models.TextField(blank=True, default="", max_length=2000),
            preserve_default=False,
        ),
    ]
