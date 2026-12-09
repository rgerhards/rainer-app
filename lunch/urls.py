from django.urls import path

from . import views


app_name = "lunch"
urlpatterns = [
    path("", views.overview, name="overview"),
    path("erfassen/", views.create, name="create"),
    path("<int:pk>/bearbeiten/", views.edit, name="edit"),
]
