from django.urls import path

from . import views


app_name = "inflation"
urlpatterns = [path("", views.overview, name="overview")]
