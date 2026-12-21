from django.urls import path

from . import detail_views, views


app_name = "vacations"
urlpatterns = [
    path("", views.overview, name="overview"),
    path("neu/", views.create, name="create"),
    path("weltkarte/<slug:revision>.png", views.world_map_image, name="world_map_image"),
    path("reisen/<int:pk>/", views.review, name="review"),
    path("reisen/<int:pk>/details/", detail_views.detail, name="detail"),
    path("reisen/<int:pk>/bilder/<int:photo_pk>/", detail_views.photo, name="photo"),
    path("reisen/<int:pk>/weitere/", views.review, {"additional": True}, name="additional"),
    path("quellen/<int:pk>/original/", views.original, name="original"),
]
