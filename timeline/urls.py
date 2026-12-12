from django.urls import path

from . import views


app_name = "timeline"
urlpatterns = [
    path("", views.overview, name="overview"),
    path("eintraege/", views.records, name="records"),
    path("eintrag/<int:pk>/", views.detail, name="detail"),
    path("quelle/<int:pk>/", views.original, name="original"),
]
