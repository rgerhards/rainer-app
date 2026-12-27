from django.apps import apps
from django.urls import path

from . import views


app_name = "water"
urlpatterns = [
    path("zaehler/", views.meters, name="meters"),
    path("zaehler/neu/", views.meter_edit, name="meter_create"),
    path("zaehler/<int:pk>/bearbeiten/", views.meter_edit, name="meter_edit"),
    path("zaehler/<int:pk>/loeschen/", views.meter_delete, name="meter_delete"),
    path("zaehler/<int:pk>/foto/", views.photo, name="photo"),
    path("", views.overview, name="overview"),
    path("fotos/", views.photo_archive, name="photo_archive"),
    path("fotos/<int:pk>/", views.reading_photo, name="reading_photo"),
    path("fotos/<int:pk>/bild/", views.reading_photo_image, name="reading_photo_image"),
    path("fotos/<int:pk>/schutz/", views.pin_reading_photo, name="pin_reading_photo"),
    path("fotos/<int:pk>/loeschen/", views.delete_reading_photo, name="delete_reading_photo"),
    path("ablesung/", views.create, name="create"),
    path("ablesung/<int:pk>/", views.edit, name="edit"),
    path("ablesung/<int:pk>/loeschen/", views.delete, name="delete"),
]

if apps.is_installed("lunch"):
    from . import mobile

    urlpatterns += [
        path("mobil/vortag/", mobile.previous, name="mobile_previous"),
        path("mobil/foto/", mobile.photo, name="mobile_photo"),
        path("mobil/speichern/", mobile.save_photo, name="mobile_save_photo"),
    ]
