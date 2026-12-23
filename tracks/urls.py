from django.urls import path

from . import hike_photos, hike_views, vacation_views, views


app_name = "tracks"
urlpatterns = [
    path("wanderungen/", hike_views.hikes, name="hikes"),
    path("<int:pk>/wanderung/", hike_views.new, name="hike_new"),
    path("wanderungen/<int:pk>/", hike_views.detail, name="hike"),
    path("wanderungen/<int:pk>/bearbeiten/", hike_views.edit, name="hike_edit"),
    path("wanderungen/<int:pk>/begehung/", hike_views.decide, name="hike_decide"),
    path("wanderungen/<int:pk>/fotos/", hike_photos.upload, name="hike-photo-upload"),
    path("wanderungen/<int:pk>/fotos/<int:photo_pk>/", hike_photos.image, name="hike-photo"),
    path("wanderungen/<int:pk>/fotos/<int:photo_pk>/loeschen/", hike_photos.delete, name="hike-photo-delete"),
    path("", views.overview, name="overview"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/original.gpx", views.original, name="original"),
    path("<int:pk>/urlaub/", vacation_views.review_link, name="vacation-link"),
]
