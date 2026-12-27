from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django import forms
from django.utils import timezone

from .location_access import confirmed_days, trip_window


_FOLDS = [("0", "Erste Uhrzeit"), ("1", "Zweite Uhrzeit")]


def _instant(value, zone, fold):
    try:
        local = datetime.fromisoformat(value)
    except ValueError as exc:
        raise forms.ValidationError("Gib ein Datum mit Uhrzeit ein.") from exc
    if local.tzinfo or not 2 <= local.year <= 9998 or "T" not in value:
        raise forms.ValidationError("Gib ein Datum mit Ortszeit ein.")
    instant = local.replace(tzinfo=zone, fold=int(fold)).astimezone(UTC)
    if instant.astimezone(zone).replace(tzinfo=None) != local:
        raise forms.ValidationError("Diese Ortszeit wurde bei der Zeitumstellung übersprungen.")
    return instant


class LocationScopeForm(forms.Form):
    starts = forms.CharField(
        label="Abfahrt", max_length=30,
        widget=forms.DateTimeInput(attrs={"type": "datetime-local", "step": "1"}),
    )
    ends = forms.CharField(
        label="Rückkehr", max_length=30,
        widget=forms.DateTimeInput(attrs={"type": "datetime-local", "step": "1"}),
    )
    time_zone = forms.CharField(label="Reisezeitzone", max_length=100)
    starts_fold = forms.ChoiceField(label="Abfahrt bei doppelter Ortszeit", choices=_FOLDS, required=False)
    ends_fold = forms.ChoiceField(label="Rückkehr bei doppelter Ortszeit", choices=_FOLDS, required=False)
    confirm_boundaries = forms.BooleanField(
        label="Die angegebenen Uhrzeiten entsprechen meiner Abfahrt und Rückkehr.",
        error_messages={"required": "Bestätige die tatsächlichen Uhrzeiten der Reise."},
    )

    def __init__(self, vacation, share, *args, **kwargs):
        self.vacation = vacation
        initial = {"time_zone": timezone.get_current_timezone_name(), "starts_fold": "0", "ends_fold": "0"}
        if share:
            zone = ZoneInfo(share.time_zone)
            initial["time_zone"] = share.time_zone
            for name, instant in [("starts", share.starts_at), ("ends", share.ends_at)]:
                local = instant.astimezone(zone)
                initial[name] = local.replace(tzinfo=None).isoformat()
                initial[name + "_fold"] = str(local.fold)
        else:
            if vacation.start_date:
                initial["starts"] = vacation.start_date.isoformat() + "T00:00"
            if vacation.end_date:
                initial["ends"] = vacation.end_date.isoformat() + "T23:59:59"
        super().__init__(*args, initial=initial, **kwargs)

    def clean_time_zone(self):
        try:
            return ZoneInfo(self.cleaned_data["time_zone"])
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise forms.ValidationError("Gib eine Zeitzone wie Europe/Berlin ein.") from exc

    def clean(self):
        data = super().clean()
        zone = data.get("time_zone")
        if zone is None:
            return data
        for field in ("starts", "ends"):
            if field in data:
                try:
                    data[field + "_at"] = _instant(data[field], zone, data.get(field + "_fold") or "0")
                except forms.ValidationError as exc:
                    self.add_error(field, exc)
        start, end = data.get("starts_at"), data.get("ends_at")
        if start is None or end is None:
            return data
        if not timedelta(0) < end - start <= timedelta(days=366):
            raise forms.ValidationError("Wähle einen Zeitraum von höchstens 366 Tagen mit einer Rückkehr nach der Abfahrt.")
        if trip_window(self.vacation, zone, start, end) != (start, end):
            raise forms.ValidationError("Abfahrt und Rückkehr müssen innerhalb des Reisezeitraums liegen.")
        data["days"] = confirmed_days(start, end, zone)
        return data
