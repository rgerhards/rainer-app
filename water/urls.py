from django.apps import apps
from django.urls import path

from . import views


app_name = "water"
urlpatterns = [
    path("zaehler/", views.meters, name="meters"),
    path("zaehler/<int:pk>/foto/", views.photo, name="photo"),
    path("", views.overview, name="overview"),
    path("ablesung/", views.create, name="create"),
    path("ablesung/<int:pk>/", views.edit, name="edit"),
    path("ablesung/<int:pk>/loeschen/", views.delete, name="delete"),
]

if apps.is_installed("lunch"):
    from . import mobile

    urlpatterns += [
        path("mobil/foto/", mobile.photo, name="mobile_photo"),
        path("mobil/speichern/", mobile.save_photo, name="mobile_save_photo"),
    ]
