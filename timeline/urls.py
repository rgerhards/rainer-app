from django.urls import path

from . import charging_status, ev, flight_views, motorway, road_gap, vehicle_views, views, waypoints, wifi_views


app_name = "timeline"
urlpatterns = [
    path("ladeplanung/", ev.planner, name="ev"),
    path("ladeplanung/autobahn/", motorway.motorway, name="motorway"),
    path("ladeplanung/status/", charging_status.status, name="charging-status"),
    path("", views.overview, name="overview"),
    path("fluege/importieren/", flight_views.flight_import, name="flight_import"),
    path("fluege/<int:pk>/bearbeiten/", flight_views.flight_edit, name="flight_edit"),
    path("fluege/<int:pk>/gpx/", flight_views.flight_gpx, name="flight_gpx"),
    path("fluege/<int:pk>/loeschen/", flight_views.flight_delete, name="flight_delete"),
    path("messungen/", views.measurements, name="measurements"),
    path("fahrzeuge/", vehicle_views.vehicle_list, name="vehicles"),
    path("fahrzeuge/neu/", vehicle_views.vehicle_form, name="vehicle_new"),
    path("fahrzeuge/<str:tag>/bearbeiten/", vehicle_views.vehicle_form, name="vehicle_edit"),
    path("fahrzeuge/<str:tag>/loeschen/", vehicle_views.vehicle_form, {"delete": True}, name="vehicle_delete"),
    path("wlan-orte/", wifi_views.wifi_places, name="wifi_places"),
    path("wlan-orte/neu/", wifi_views.wifi_place_form, name="wifi_place_new"),
    path("wlan-orte/<uuid:poi>/bearbeiten/", wifi_views.wifi_place_form, name="wifi_place_edit"),
    path("wlan-orte/<uuid:poi>/loeschen/", wifi_views.wifi_delete, name="wifi_place_delete"),
    path("wlan-orte/<uuid:poi>/bereiche/neu/", wifi_views.wifi_area_form, name="wifi_area_new"),
    path("wlan-orte/<uuid:poi>/bereiche/<uuid:area_id>/bearbeiten/", wifi_views.wifi_area_form, name="wifi_area_edit"),
    path("wlan-orte/<uuid:poi>/bereiche/<uuid:area_id>/loeschen/", wifi_views.wifi_delete, name="wifi_area_delete"),
    path("eintraege/", views.records, name="records"),
    path("eintrag/<int:pk>/", views.detail, name="detail"),
    path("quelle/<int:pk>/", views.original, name="original"),
    path("tagebuch/wegpunkt/strasse/", road_gap.preview, name="road_gap"),
    path("tagebuch/wegpunkt/speichern/", waypoints.waypoint_save, name="waypoint_save"),
    path("tagebuch/wegpunkt/entfernen/", waypoints.waypoint_delete, name="waypoint_delete"),
    path("tagebuch/routingvergleich/", views.routing_comparison, name="routing_comparison"),
]
