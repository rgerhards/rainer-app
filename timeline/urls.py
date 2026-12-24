from django.urls import path

from . import charging_status, ev, motorway, road_gap, views, waypoints


app_name = "timeline"
urlpatterns = [
    path("ladeplanung/", ev.planner, name="ev"),
    path("ladeplanung/autobahn/", motorway.motorway, name="motorway"),
    path("ladeplanung/status/", charging_status.status, name="charging-status"),
    path("", views.overview, name="overview"),
    path("messungen/", views.measurements, name="measurements"),
    path("eintraege/", views.records, name="records"),
    path("eintrag/<int:pk>/", views.detail, name="detail"),
    path("quelle/<int:pk>/", views.original, name="original"),
    path("tagebuch/wegpunkt/strasse/", road_gap.preview, name="road_gap"),
    path("tagebuch/wegpunkt/speichern/", waypoints.waypoint_save, name="waypoint_save"),
    path("tagebuch/wegpunkt/entfernen/", waypoints.waypoint_delete, name="waypoint_delete"),
]
