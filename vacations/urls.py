from django.urls import path

from . import views


app_name = "vacations"
urlpatterns = [
    path("", views.overview, name="overview"),
    path("reisen/<int:pk>/", views.review, name="review"),
    path("reisen/<int:pk>/weitere/", views.review, {"additional": True}, name="additional"),
    path("quellen/<int:pk>/original/", views.original, name="original"),
]
