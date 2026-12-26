from django import forms
from django.core.exceptions import ValidationError


class LabelField(forms.CharField):
    def validate(self, value):
        super().validate(value)
        if len(value.encode("utf-16-le")) > 2 * self.max_length:
            raise ValidationError(f"Der Name darf bis zu {self.max_length} Zeichen umfassen.")
        if any(ord(char) < 32 for char in value):
            raise ValidationError("Der Name enthält ein ungültiges Zeichen.")


class CoordinateField(forms.FloatField):
    def __init__(self, **kwargs):
        super().__init__(widget=forms.TextInput(attrs={"inputmode": "decimal"}), **kwargs)

    def to_python(self, value):
        if isinstance(value, str):
            value = value.replace(",", ".")
        return super().to_python(value)


class RevisionForm(forms.Form):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)


class PlaceForm(RevisionForm):
    name = LabelField(label="Name des Orts", max_length=80)
    ssid = forms.CharField(
        label="WLAN-Name (SSID)", max_length=64, strip=False,
        help_text="Den exakten WLAN-Namen eingeben, ohne zusätzliche Anführungszeichen.",
        widget=forms.TextInput(attrs={"autocapitalize": "none", "spellcheck": "false", "autocomplete": "off"}),
    )
    home = forms.BooleanField(
        label="Als Zuhause festlegen", required=False,
        help_text="Ein bisheriges Zuhause verliert diese Kennzeichnung.",
    )
    pause = forms.BooleanField(
        label="Standortaufzeichnung im WLAN pausieren", required=False, initial=True,
    )

    def clean_ssid(self):
        value = self.cleaned_data["ssid"]
        if len(value.encode("utf-8")) > 64:
            raise ValidationError("Der WLAN-Name muss 1 bis 64 UTF-8-Bytes umfassen.")
        return value


class AreaForm(RevisionForm):
    area = LabelField(
        label="Name des Bereichs", max_length=60, required=False,
        help_text="Optional, etwa „Haupthaus“ oder „Garten“.",
    )
    lat = CoordinateField(label="Breitengrad", min_value=-90, max_value=90)
    lon = CoordinateField(label="Längengrad", min_value=-180, max_value=180)
    radius = forms.IntegerField(
        label="Radius in Metern", min_value=25, max_value=1000, initial=150,
        help_text="25 bis 1.000 Meter um die angegebenen Koordinaten.",
        widget=forms.NumberInput(attrs={"inputmode": "numeric"}),
    )


class NewPlaceForm(PlaceForm, AreaForm):
    field_order = ("revision", "name", "ssid", "home", "pause", "area", "lat", "lon", "radius")
