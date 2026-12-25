from django.urls import path

from . import views


app_name = "water"
urlpatterns = [
    path("", views.overview, name="overview"),
    path("ablesung/", views.create, name="create"),
    path("ablesung/<int:pk>/", views.edit, name="edit"),
    path("ablesung/<int:pk>/loeschen/", views.delete, name="delete"),
]
