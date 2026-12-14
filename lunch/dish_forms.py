from django import forms
from django.db import IntegrityError, transaction

from core.images import ACCEPT

from .images import normalize_dish_photo
from .models import Dish, DishTag
from .recipes import MAX_SERVINGS

MAX_TAGS = 12


class DishForm(forms.ModelForm):
    duplicate_name_message = "Unter diesem Namen gibt es bereits ein Gericht."
    upload = forms.FileField(
        label="Foto (optional)",
        required=False,
        widget=forms.FileInput(attrs={"accept": ACCEPT}),
        help_text="JPEG, PNG oder WebP, höchstens 12 MB.",
    )
    remove_photo = forms.BooleanField(label="Vorhandenes Foto entfernen", required=False)
    tag_names = forms.CharField(
        label="Schlagwörter (optional)",
        required=False,
        max_length=600,
        help_text="Durch Komma getrennt, zum Beispiel: vegetarisch, schnell, Suppe.",
    )
    servings = forms.IntegerField(
        label="Portionen", required=False, min_value=1, max_value=MAX_SERVINGS,
        widget=forms.NumberInput(attrs={"inputmode": "numeric"}),
    )
    total_minutes = forms.IntegerField(
        label="Zeit in Minuten", required=False, min_value=1, max_value=6000,
        widget=forms.NumberInput(attrs={"inputmode": "numeric"}),
    )

    field_order = [
        "name", "tag_names", "servings", "total_minutes", "source", "ingredients", "steps", "recipe",
        "favorite", "upload", "remove_photo",
    ]

    class Meta:
        model = Dish
        fields = ["name", "servings", "total_minutes", "source", "ingredients", "steps", "recipe", "favorite"]
        labels = {
            "name": "Name",
            "source": "Quelle (optional)",
            "ingredients": "Zutaten",
            "steps": "Zubereitung",
            "recipe": "Notizen (optional)",
            "favorite": "Als Favorit merken",
        }
        help_texts = {
            "source": "Internetadresse, Buch oder Person, von der das Rezept stammt.",
            "ingredients": "Eine Zutat pro Zeile, Menge zuerst, zum Beispiel „200 g Mehl“. "
                           "So lässt sich das Rezept auf andere Portionen umrechnen.",
            "steps": "Ein Schritt pro Zeile.",
        }
        widgets = {
            "name": forms.Textarea(attrs={"rows": 2}),
            "source": forms.TextInput(attrs={"autocomplete": "off"}),
            "ingredients": forms.Textarea(attrs={"rows": 8}),
            "steps": forms.Textarea(attrs={"rows": 10}),
            "recipe": forms.Textarea(attrs={"rows": 4}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.initial["tag_names"] = ", ".join(tag.name for tag in self.instance.tags.all())
        if not getattr(self.instance, "has_photo", False):
            del self.fields["remove_photo"]

    def name_in_use(self, name):
        return Dish.objects.filter(
            owner_id=self.instance.owner_id, name_key=Dish.key_for_name(name),
        ).exclude(pk=self.instance.pk).exists()

    def clean_name(self):
        name = self.cleaned_data["name"]
        if self.name_in_use(name):
            raise forms.ValidationError(self.duplicate_name_message)
        return name

    def clean_tag_names(self):
        names = {}
        for raw in self.cleaned_data["tag_names"].split(","):
            name = DishTag.normalize_name(raw)
            if not name:
                continue
            if len(name) > 40:
                raise forms.ValidationError("Ein Schlagwort darf höchstens 40 Zeichen lang sein.")
            names.setdefault(DishTag.key_for_name(name), name)
        if len(names) > MAX_TAGS:
            raise forms.ValidationError(f"Höchstens {MAX_TAGS} Schlagwörter pro Gericht.")
        return names

    def clean_upload(self):
        upload = self.cleaned_data["upload"]
        if upload:
            return normalize_dish_photo(upload)
        return None

    def clean(self):
        data = super().clean()
        if data.get("upload") and data.get("remove_photo"):
            self.add_error("remove_photo", "Wähle ein neues Foto oder entferne das vorhandene.")
        return data

    def save_if_valid(self):
        if not self.is_valid():
            return False
        dish = self.save(commit=False)
        updates = list(self.Meta.fields)
        photo = self.cleaned_data["upload"]
        if photo or self.cleaned_data.get("remove_photo"):
            dish.photo = photo
            updates.append("photo")
        try:
            with transaction.atomic():
                dish.save(update_fields=updates if dish.pk else None)
                self._save_tags(dish)
        except IntegrityError:
            if not self.name_in_use(dish.name):
                raise
            self.add_error("name", self.duplicate_name_message)
            return False
        return True

    def _save_tags(self, dish):
        wanted = self.cleaned_data["tag_names"]
        tags = []
        for key, name in wanted.items():
            tag, _ = DishTag.objects.get_or_create(owner_id=dish.owner_id, name_key=key, defaults={"name": name})
            tags.append(tag)
        dish.tags.set(tags)
        DishTag.objects.filter(owner_id=dish.owner_id, dishes__isnull=True).delete()
