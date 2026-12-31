from django.urls import path

from . import views


app_name = "rain"
urlpatterns = [
    path("", views.overview, name="overview"),
    path("messung/", views.create, name="create"),
    path("messung/<int:pk>/", views.edit, name="edit"),
    path("messung/<int:pk>/loeschen/", views.delete, name="delete"),
]
