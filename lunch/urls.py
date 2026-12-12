from django.urls import path

from . import dish_views, views


app_name = "lunch"
urlpatterns = [
    path("", views.overview, name="overview"),
    path("erfassen/", views.create, name="create"),
    path("<int:pk>/bearbeiten/", views.edit, name="edit"),
    path("gerichte/", dish_views.dish_list, name="dishes"),
    path("gerichte/neu/", dish_views.dish_create, name="dish_create"),
    path("gerichte/<int:pk>/", dish_views.dish_detail, name="dish_detail"),
    path("gerichte/<int:pk>/bearbeiten/", dish_views.dish_edit, name="dish_edit"),
    path("gerichte/<int:pk>/foto/", dish_views.dish_photo, name="dish_photo"),
    path("gerichte/<int:pk>/vorschau/", dish_views.dish_photo, {"thumbnail": True}, name="dish_thumbnail"),
]
