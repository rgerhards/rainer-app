from django.urls import path

from . import energy_views

app_name = "energy"

urlpatterns = [
    path("", energy_views.overview, name="overview"),
    path("strompreis/", energy_views.price_history, name="price_history"),
]
