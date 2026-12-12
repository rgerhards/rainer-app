from django.urls import path

from . import training, views

app_name = "health"
urlpatterns = [
    path("", views.overview, name="overview"),
    path("messverlauf/", views.measurements, name="measurements"),
    path("archiv/", views.archive, name="archive"),
    path("trainings/", training.overview, name="training"),
    path("trainings/<int:pk>/strecke.json", training.geometry, name="route_geometry"),
    path("trainings/<int:pk>/strecke.png", training.preview, name="route_preview"),
    path("trainings/<int:pk>/training.tcx", training.download, name="route_download"),
    path("diagramme/", views.archive_charts, name="archive_charts"),
    path("google/datennutzung/", views.disclosure, name="disclosure"),
    path("google/verbinden/", views.connect, name="connect"),
    path("google/rueckkehr/", views.oauth_callback, name="oauth_callback"),
    path("google/abrufen/", views.sync, name="sync"),
    path("google/daten-entfernen/", views.removal, name="removal"),
    path("google/daten-loeschen/", views.remove, name="remove"),
]
