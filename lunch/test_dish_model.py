from datetime import date

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from .forms import LunchEntryForm
from .models import Dish, LunchEntry


class DishModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="lunch-owner")
        cls.other = get_user_model().objects.create_user(username="lunch-other")

    def test_names_are_unique_per_account_after_normalization(self):
        original = Dish.objects.create(owner=self.owner, name="  Straße\r\nmit Pilzen ")
        self.assertEqual(original.name, "Straße\nmit Pilzen")
        Dish.objects.create(owner=self.other, name="STRASSE\nmit Pilzen")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Dish.objects.create(owner=self.owner, name="strasse\nmit Pilzen")

        original.name = "Lange Zutatenliste " + "🍄" * 1800
        original.save(update_fields=["name"])
        original.refresh_from_db()
        self.assertEqual(original.name_key, Dish.key_for_name(original.name))

    def test_suggestions_and_matching_are_account_scoped(self):
        own = Dish.objects.create(owner=self.owner, name="Suppe\nmit Brot")
        foreign = Dish.objects.create(owner=self.other, name="Pizza")
        form = LunchEntryForm(
            {"date": "2026-01-01", "meal": "  SUPPE\r\nmit Brot  ", "dish": foreign.pk},
            instance=LunchEntry(owner=self.owner),
        )
        self.assertEqual(list(form.dish_names), [own.name])
        self.assertTrue(form.save_if_valid(), form.errors)
        self.assertEqual(form.instance.dish, own)
        self.assertEqual(form.instance.meal, "  SUPPE\r\nmit Brot  ")

        free_text = LunchEntryForm(
            {"date": "2026-01-02", "meal": "Pizza", "dish": foreign.pk},
            instance=LunchEntry(owner=self.owner),
        )
        self.assertTrue(free_text.save_if_valid(), free_text.errors)
        self.assertIsNone(free_text.instance.dish_id)
        self.assertEqual(Dish.objects.count(), 2)

    def test_edit_preserves_historical_text_and_link_after_rename(self):
        original_meal = "Suppe\nmit Brot"
        own = Dish.objects.create(owner=self.owner, name=original_meal)
        entry = LunchEntry.objects.create(owner=self.owner, date=date(2026, 1, 1), meal=original_meal, dish=own)
        own.name = "Gemüsesuppe"
        own.save(update_fields=["name"])
        replacement = Dish.objects.create(owner=self.owner, name=original_meal)

        data = {"date": "2026-01-01", "meal": "Suppe\r\nmit Brot", "comment": "War gut"}
        form = LunchEntryForm(data, instance=entry)
        self.assertTrue(form.save_if_valid(), form.errors)
        entry.refresh_from_db()
        self.assertEqual((entry.meal, entry.comment, entry.dish_id), (original_meal, "War gut", own.pk))

        next_entry = LunchEntryForm({**data, "date": "2026-01-02"}, instance=LunchEntry(owner=self.owner))
        self.assertTrue(next_entry.save_if_valid(), next_entry.errors)
        self.assertEqual(next_entry.instance.dish_id, replacement.pk)

        own.delete()
        entry.refresh_from_db()
        self.assertIsNone(entry.dish_id)
        self.assertEqual(entry.meal, original_meal)


class SeedDishesMigrationTests(TransactionTestCase):
    def test_existing_entries_are_linked_per_account_without_rewriting_history(self):
        migrate_from = [("lunch", "0002_lunchentry_comment")]
        migrate_to = [("lunch", "0004_seed_dishes")]
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes("lunch")
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(latest))
        executor.migrate(migrate_from)
        old_apps = executor.loader.project_state(migrate_from).apps
        users = old_apps.get_model("auth", "User").objects
        entries = old_apps.get_model("lunch", "LunchEntry").objects
        owner = users.create(username="historical-owner")
        other = users.create(username="historical-other")
        old = entries.create(owner=owner, date=date(2026, 1, 1), meal="  STRASSE\r\nmit Pilzen  ", comment="Original")
        recent = entries.create(owner=owner, date=date(2026, 1, 2), meal="Straße\nmit Pilzen")
        foreign = entries.create(owner=other, date=date(2026, 1, 1), meal=recent.meal)
        blank = entries.create(owner=owner, date=date(2026, 1, 3), meal=" ")

        executor = MigrationExecutor(connection)
        executor.migrate(migrate_to)
        new_apps = executor.loader.project_state(migrate_to).apps

        self.assertEqual(new_apps.get_model("lunch", "Dish").objects.count(), 2)
        migrated = new_apps.get_model("lunch", "LunchEntry").objects.select_related("dish").in_bulk(
            [old.pk, recent.pk, foreign.pk, blank.pk],
        )
        self.assertEqual(migrated[old.pk].meal, old.meal)
        self.assertEqual(migrated[old.pk].comment, old.comment)
        self.assertEqual(migrated[old.pk].dish.name, recent.meal)
        self.assertEqual(migrated[old.pk].dish_id, migrated[recent.pk].dish_id)
        self.assertEqual(migrated[foreign.pk].dish.owner_id, other.pk)
        self.assertIsNone(migrated[blank.pk].dish_id)
