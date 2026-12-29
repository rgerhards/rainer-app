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
        label="WLAN-Namen (SSIDs)", strip=False,
        help_text="Ein exakter WLAN-Name pro Zeile. Leerzeichen im Namen bleiben erhalten.",
        widget=forms.Textarea(attrs={
            "rows": 3, "autocapitalize": "none", "spellcheck": "false", "autocomplete": "off",
        }),
    )
    home = forms.BooleanField(
        label="Als Zuhause festlegen", required=False,
        help_text="Ein bisheriges Zuhause verliert diese Kennzeichnung.",
    )
    pause = forms.BooleanField(
        label="Standortaufzeichnung bei erkanntem Aufenthalt pausieren", required=False, initial=True,
        help_text="Diese Einstellung gilt für alle Bereiche des Orts.",
    )

    def clean_ssid(self):
        from lunch.wifi_places import MAX_SSIDS, _validate_ssid

        # A browser submits textarea line breaks as CRLF. Split only on line
        # breaks, since spaces and other characters can belong to a WLAN name.
        lines = self.cleaned_data["ssid"].replace("\r\n", "\n").split("\n")
        ssids = [line for line in lines if line]
        if not ssids or len(ssids) > MAX_SSIDS:
            raise ValidationError(f"Gib 1 bis {MAX_SSIDS} WLAN-Namen ein.")
        if len(set(ssids)) != len(ssids):
            raise ValidationError("Gib jeden WLAN-Namen pro Ort einmal ein.")
        try:
            for ssid in ssids:
                _validate_ssid(f'"{ssid}"')
        except ValueError as exc:
            raise ValidationError("Jeder WLAN-Name muss 1 bis 64 UTF-8-Bytes umfassen.") from exc
        return ssids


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
