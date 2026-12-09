from django.urls import path

from . import vacation_views, views


app_name = "tracks"
urlpatterns = [
    path("", views.overview, name="overview"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/original.gpx", views.original, name="original"),
    path("<int:pk>/urlaub/", vacation_views.review_link, name="vacation-link"),
]
