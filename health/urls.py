from django.urls import path

from . import capture_views, journal, photo_views, training, vaccinations, views

app_name = "health"
urlpatterns = [
    path("gewicht/fotos/", photo_views.archive, name="photo_archive"),
    path("gewicht/fotos/speichern/", photo_views.upload, name="photo_upload"),
    path("gewicht/fotos/<uuid:pk>/bild/", photo_views.image, name="photo_image"),
    path("gewicht/fotos/<uuid:pk>/", photo_views.manage, name="photo_manage"),
    path("mobil/gewicht/foto/", photo_views.mobile_upload, name="mobile_photo"),
    path("gewicht/erfassen/", capture_views.capture, name="capture"),
    path("mobil/gewicht/", capture_views.mobile_weight, name="mobile_weight"),
    path("", views.overview, name="overview"),
    path("tagebuch/", journal.journal, name="journal"),
    path("tagebuch/<int:pk>/", journal.journal, name="journal_edit"),
    path("tagebuch/<int:pk>/loeschen/", journal.remove, name="journal_delete"),
    path("impfungen/", vaccinations.overview, name="vaccinations"),
    path("impfungen/neu/", vaccinations.edit, name="vaccination_add"),
    path("impfungen/<int:pk>/", vaccinations.edit, name="vaccination_edit"),
    path("impfungen/<int:pk>/loeschen/", vaccinations.remove, name="vaccination_delete"),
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
