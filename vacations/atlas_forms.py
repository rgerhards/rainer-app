from django import forms

from core.images import ACCEPT, normalize_photo
from .models import AtlasEntry, Destination


class EntryForm(forms.ModelForm):
    photo = forms.FileField(label="Bild", required=False, widget=forms.FileInput(attrs={"accept": ACCEPT}))
    remove_image = forms.BooleanField(label="Bild entfernen", required=False)

    def clean_photo(self):
        image = self.cleaned_data["photo"]
        if image:
            self.instance.picture = normalize_photo(image, max_edge=960, max_bytes=180000)[1]
        return image

    def clean_remove_image(self):
        if self.cleaned_data["remove_image"]:
            self.instance.picture = None
        return self.cleaned_data["remove_image"]

    class Meta:
        model = AtlasEntry
        fields = ["title", "kind", "body", "source", "latitude", "longitude", "climate", "day"]
        widgets = {
            "day": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "climate": forms.TextInput(),
            "body": forms.Textarea(attrs={"rows": 7}),
        }
        help_texts = {
            "climate": "Optional, zwölf Tageshöchstwerte in °C, z. B. [2,4,9,14,18,22,25,24,20,14,8,4]"
        }

    def clean_source(self):
        value = self.cleaned_data["source"]
        if value and not value.lower().startswith(("https://", "http://")):
            raise forms.ValidationError("Bitte eine Webadresse angeben.")
        return value

    def clean_climate(self):
        values = self.cleaned_data.get("climate")
        if values is None or values == []:
            return []
        if (
            not isinstance(values, list)
            or len(values) != 12
            or not all(type(n) in (float, int) and -90 <= n <= 70 for n in values)
        ):
            raise forms.ValidationError("Bitte zwölf Temperaturen von Januar bis Dezember eingeben.")
        return values

    def clean(self):
        data = super().clean()
        lat, lon = data.get("latitude"), data.get("longitude")
        if (
            (lat is None) != (lon is None)
            or lat is not None
            and not (-90 <= lat <= 90 and -180 <= lon <= 180)
        ):
            raise forms.ValidationError("Bitte ein gültiges Koordinatenpaar angeben.")
        return data


class DestinationForm(forms.ModelForm):
    class Meta:
        model = Destination
        fields = ["title", "description", "parent"]

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["parent"].queryset = Destination.objects.filter(owner=user).exclude(pk=self.instance.pk)

    def clean_parent(self):
        parent = self.cleaned_data["parent"]
        node = parent
        while node:
            if node.pk == self.instance.pk:
                raise forms.ValidationError("Das Ziel liegt bereits in dieser Region.")
            node = node.parent
        return parent
