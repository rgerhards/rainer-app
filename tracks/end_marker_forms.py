from django import forms


class EndTimeForm(forms.Form):
    end_time = forms.DateTimeField(
        label="Datum und Uhrzeit",
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local", "step": "1", "aria-describedby": "track-end-time-help"},
            format="%Y-%m-%dT%H:%M:%S",
        ),
    )


def point_at_or_before(segments, requested_time):
    points = [point for segment in segments for point in segment if point["time"] is not None]
    if not points or requested_time > max(point["time"] for point in points):
        raise ValueError("Der Zeitpunkt liegt außerhalb der Aufzeichnung.")
    eligible = (point for point in points if point["time"] <= requested_time)
    selected = max(eligible, key=lambda point: (point["time"], point["index"]), default=None)
    if selected is None:
        raise ValueError("Der Zeitpunkt liegt außerhalb der Aufzeichnung.")
    return selected["index"]
