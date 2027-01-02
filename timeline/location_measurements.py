from datetime import datetime, time, timedelta
from decimal import Decimal

from django.apps import apps
from django.core.paginator import Paginator
from django.db.models import Avg, Count, Q
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables


PAGE_SIZE = 50
RESULT_LABELS = {
    "first_fix": "Erster Fix",
    "fix": "Fix",
    "timeout": "Zeitlimit erreicht",
    "unavailable": "Standort nicht verfügbar",
    "cancelled": "Abgebrochen",
}
IDLE_MODE_LABELS = {
    "active": "Aktiv",
    "light": "Android Doze (leicht)",
    "deep": "Android Doze (tief)",
    "unknown": "Unbekannt",
}
TRIGGER_LABELS = {
    "initial": "Aufzeichnungsstart",
    "interval": "Reguläres Intervall",
    "wifi_exit": "WLAN verlassen",
    "motion": "Bewegung erkannt",
    "resume": "Aufzeichnung fortgesetzt",
    "activity": "Android-Aktivität erkannt",
    "car_start": "Fahrtbeginn erkannt",
    "car_end": "Fahrtende erkannt",
    "bt_start": "Bluetooth-Verbindung zum Auto hergestellt",
    "bt_end": "Bluetooth-Verbindung zum Auto getrennt",
    "deep_drive": "Autofahrt in tiefem Doze",
}
LIVE_DURATION_LABELS = {
    "first_fix": "Zeit bis zum ersten Fix",
    "fix": "Seit letzter Live-Messung",
    "cancelled": "Restzeit bis zum Ende",
}
POWER_EVENT_LABELS = {
    "start": "Diagnoseaufzeichnung gestartet",
    "stop": "Diagnoseaufzeichnung beendet",
    "screen_on": "Bildschirm eingeschaltet",
    "screen_off": "Bildschirm ausgeschaltet",
    "user_present": "Gerät entsperrt",
    "light_changed": "Leichter Doze geändert",
    "deep_changed": "Tiefer Doze geändert",
    "saver_changed": "Energiesparmodus geändert",
    "power_connected": "Strom angeschlossen",
    "power_disconnected": "Strom getrennt",
    "motion": "Signifikante Bewegung erkannt",
    "test_on": "Doze-Test im Heimnetz eingeschaltet",
    "test_off": "Doze-Test im Heimnetz ausgeschaltet",
    "sample_start": "Messung gestartet",
    "sample_end": "Messung beendet",
    "drive_request": "Standortabfrage für Autofahrt in tiefem Doze gestartet",
    "drive_release": "Standortabfrage für Autofahrt in tiefem Doze beendet",
    "vehicle_enter": "Fahrt begonnen",
    "vehicle_exit": "Fahrt beendet",
    "walk_enter": "Gehen begonnen",
    "walk_exit": "Gehen beendet",
    "run_enter": "Laufen begonnen",
    "run_exit": "Laufen beendet",
    "bike_enter": "Radfahren begonnen",
    "bike_exit": "Radfahren beendet",
    "still_enter": "Stillstand erkannt",
    "still_exit": "Stillstand beendet",
    "activity_wifi": "Bewegungsmessung wegen WLAN-Pause übersprungen",
    "activity_busy": "Bewegungsmessung übersprungen, da bereits eine Messung läuft",
    "activity_recent": "Bewegungsmessung wegen kurzem Abstand zur letzten Messung übersprungen",
    "activity_deep": "Bewegungsmessung in tiefem Doze übersprungen",
    "activity_stale": "Bewegungsmessung wegen verspäteter Aktivitätsmeldung übersprungen",
    "activity_off": "Bewegungsmessung in den Einstellungen ausgeschaltet",
    "activity_blocked": "Android konnte den Aufzeichnungsdienst nicht starten",
    "service_recovered": "Aufzeichnungsdienst wieder gestartet",
    "activity_sample": "Aktivitätseinschätzung",
    "wifi_grace": "WLAN-Verbindung unterbrochen, 15 Sekunden Wartezeit gestartet",
    "wifi_rejoined": "Mit demselben WLAN wieder verbunden",
    "wifi_expired": "WLAN nach 15 Sekunden weiterhin getrennt",
    "wifi_switch": "Mit einem anderen WLAN verbunden",
    "wifi_vehicle": "WLAN-Wartezeit wegen erkannter Fahrt übersprungen",
    "wifi_connected": "WLAN verbunden",
    "wifi_lost": "WLAN-Verbindung verloren",
    "wifi_snapshot": "WLAN beim Start bereits verbunden",
    "wifi_identified": "WLAN-Name nachträglich lesbar",
    "bt_connected": "Bluetooth-Gerät verbunden",
    "bt_disconnected": "Bluetooth-Verbindung getrennt",
}
ACTIVITY_SCORE_LABELS = {
    "vehicle": "Im Fahrzeug",
    "bike": "Radfahren",
    "foot": "Zu Fuß",
    "still": "Stillstand",
    "unknown": "Unbekannt",
    "tilt": "Gerät gekippt",
    "walk": "Gehen",
    "run": "Laufen",
}


def _owned_measurements(owner):
    if not apps.is_installed("lunch"):
        return None
    return apps.get_model("lunch", "LocationMeasurement").objects.filter(account__user=owner)


@sensitive_variables()
def day_measurements(owner, day, page_number):
    owned = _owned_measurements(owner)
    if owned is None:
        return None

    zone = timezone.get_current_timezone()
    start = datetime.combine(day, time.min, tzinfo=zone)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
    rows = owned.filter(recorded_at__gte=start, recorded_at__lt=end)
    power_events = list(apps.get_model("lunch", "PowerEvent").objects.filter(
        account__user=owner, recorded_at__gte=start, recorded_at__lt=end,
    ).order_by("recorded_at", "pk"))
    for event in power_events:
        event.label = POWER_EVENT_LABELS.get(event.kind, "Unbekanntes Ereignis")
        if event.kind in event.WIFI_IDENTITY_KINDS:
            if event.wifi_known is None:
                event.wifi_status = "WLAN-Name nicht lesbar"
            else:
                event.wifi_status = (
                    "WLAN-Name konfiguriert" if event.wifi_known else "WLAN-Name nicht konfiguriert"
                )
        if event.activity_elapsed_ms is not None:
            delay_ms = event.elapsed_ms - event.activity_elapsed_ms
            event.activity_at = event.recorded_at - timedelta(milliseconds=delay_ms)
            event.activity_delay_s = Decimal(delay_ms) / 1000
        if event.kind == "activity_sample" and event.confidences:
            scores = [(ACTIVITY_SCORE_LABELS[key], value) for key, value in event.confidences.items()]
            event.activity_scores = sorted(scores, key=lambda score: (-score[1], score[0]))

    periodic = Q(mode="periodic")
    live = Q(mode="live")
    periodic_timeout = periodic & Q(result="timeout")
    timeout_with_point = periodic_timeout & Q(point_id__isnull=False)
    summary = rows.aggregate(
        count=Count("pk"),
        periodic_count=Count("pk", filter=periodic),
        periodic_average_ms=Avg("duration_ms", filter=periodic),
        periodic_timeouts=Count("pk", filter=periodic_timeout),
        periodic_timeouts_with_point=Count("pk", filter=timeout_with_point),
        periodic_timeouts_without_point=Count("pk", filter=periodic_timeout & Q(point_id__isnull=True)),
        periodic_timeout_accuracy=Avg("accuracy", filter=timeout_with_point),
        live_count=Count("pk", filter=live),
        live_first_fixes=Count("pk", filter=live & Q(result="first_fix")),
        live_fix_intervals=Count("pk", filter=live & Q(result="fix")),
        live_ends=Count("pk", filter=live & Q(result="cancelled")),
        plugged_count=Count("pk", filter=Q(plugged=True)),
        unplugged_count=Count("pk", filter=Q(plugged=False)),
    )
    if not summary["count"]:
        return {"summary": summary, "power_events": power_events}

    average = summary.pop("periodic_average_ms")
    summary["periodic_average_s"] = average / 1000 if average is not None else None
    battery_readings = rows.filter(battery__isnull=False).order_by("recorded_at", "pk").values_list("battery", flat=True)
    summary["first_battery"] = battery_readings.first()
    summary["last_battery"] = battery_readings.last()

    page = Paginator(rows.order_by("recorded_at", "pk"), PAGE_SIZE).get_page(page_number)
    for row in page:
        row.duration_s = Decimal(row.duration_ms) / 1000
        row.result_label = RESULT_LABELS.get(row.result, row.result)
        if row.result == "timeout":
            row.result_label = "Zeitlimit · Punkt gespeichert" if row.point_id else "Zeitlimit · ohne Position"
        row.duration_label = LIVE_DURATION_LABELS.get(row.result, "Dauer") if row.mode == "live" else "Messdauer"
        row.has_schedule = row.mode == "periodic" and row.planned_at is not None and row.started_at is not None
        if row.has_schedule:
            row.delay_s = (row.started_at - row.planned_at).total_seconds()
            row.idle_mode_label = IDLE_MODE_LABELS.get(row.idle_mode, "Unbekannt")
            row.end_idle_mode_label = IDLE_MODE_LABELS.get(row.end_idle_mode)
            row.trigger_label = TRIGGER_LABELS.get(row.trigger, "Unbekannt")
            if row.result == "cancelled" and row.end_idle_mode == "deep" and row.trigger != "deep_drive":
                row.result_label = "Abbruch durch tiefen Android-Doze"
    return {"summary": summary, "page": page, "power_events": power_events}
