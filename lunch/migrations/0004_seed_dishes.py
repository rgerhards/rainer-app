from hashlib import sha256

from django.db import migrations


def seed_dishes(apps, schema_editor):
    db = schema_editor.connection.alias
    dishes = apps.get_model("lunch", "Dish").objects.using(db)
    entries = apps.get_model("lunch", "LunchEntry").objects.using(db)
    dish_ids = {}
    pending = []
    unlinked = entries.filter(dish__isnull=True).only("owner", "meal").order_by("owner_id", "-date", "pk")
    for entry in unlinked.iterator():
        name = entry.meal.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not name:
            continue
        name_key = sha256(name.casefold().encode("utf-8")).hexdigest()
        key = (entry.owner_id, name_key)
        if key not in dish_ids:
            dish, _ = dishes.get_or_create(owner_id=entry.owner_id, name_key=name_key, defaults={"name": name})
            dish_ids[key] = dish.pk
        entry.dish_id = dish_ids[key]
        pending.append(entry)
        if len(pending) == 500:
            entries.bulk_update(pending, ["dish"])
            pending.clear()
    if pending:
        entries.bulk_update(pending, ["dish"])


class Migration(migrations.Migration):
    dependencies = [("lunch", "0003_dish_lunchentry_dish")]

    operations = [migrations.RunPython(seed_dishes, migrations.RunPython.noop)]
