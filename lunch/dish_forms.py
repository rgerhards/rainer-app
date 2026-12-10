from django import forms
from django.db import IntegrityError, transaction

from core.images import ACCEPT, normalize_photo

from .models import Dish


class DishForm(forms.ModelForm):
    duplicate_name_message = "Unter diesem Namen gibt es bereits ein Gericht."
    upload = forms.FileField(
        label="Foto (optional)",
        required=False,
        widget=forms.FileInput(attrs={"accept": ACCEPT}),
        help_text="JPEG, PNG oder WebP, höchstens 12 MB.",
    )
    remove_photo = forms.BooleanField(label="Vorhandenes Foto entfernen", required=False)

    class Meta:
        model = Dish
        fields = ["name", "recipe"]
        labels = {"name": "Name", "recipe": "Rezept (optional)"}
        widgets = {
            "name": forms.Textarea(attrs={"rows": 2}),
            "recipe": forms.Textarea(attrs={"rows": 10}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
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

    def clean_upload(self):
        upload = self.cleaned_data["upload"]
        if upload:
            _, normalized = normalize_photo(upload)
            return normalized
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
        updates = ["name", "recipe"]
        photo = self.cleaned_data["upload"]
        if photo or self.cleaned_data.get("remove_photo"):
            dish.photo = photo
            updates.append("photo")
        try:
            with transaction.atomic():
                dish.save(update_fields=updates if dish.pk else None)
        except IntegrityError:
            if not self.name_in_use(dish.name):
                raise
            self.add_error("name", self.duplicate_name_message)
            return False
        return True
