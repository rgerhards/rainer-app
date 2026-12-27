"""Comparison values for the same meter, using local calendar dates."""
from datetime import timedelta

from django.utils import timezone

from .models import Reading


def previous_label(owner_id, meter, at):
    day = timezone.localdate(at) - timedelta(days=1)
    previous = Reading.objects.filter(
        owner_id=owner_id, meter=meter, measured_at__date=day,
    ).first()
    if previous is None:
        return f"Vortag ({day:%d.%m.}): keine Ablesung"
    local = timezone.localtime(previous.measured_at)
    value = f"{previous.value:.3f}".replace(".", ",")
    return f"Vortag ({local:%d.%m., %H:%M}): {value} m³"


def latest_reading(owner_id, meter, at):
    reading = Reading.objects.filter(owner_id=owner_id, meter=meter, measured_at__lte=at).first()
    if reading is None:
        return None
    return {
        "measured_at": reading.measured_at.isoformat(),
        "value": f"{reading.value:.3f}",
        "removed_at": meter.removed_at.isoformat() if meter and meter.removed_at else None,
    }
