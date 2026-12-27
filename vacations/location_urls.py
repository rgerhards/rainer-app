from django.urls import path

from . import location_views


urlpatterns = [
    path("", location_views.manage, name="location-sharing"),
    path("empfangen/<int:share_pk>/", location_views.received, name="location-received"),
    path("neu/", location_views.edit, name="location-new"),
    path("neu/freigeben/", location_views.confirm, name="location-confirm"),
    path("<int:share_pk>/bearbeiten/", location_views.edit, name="location-edit"),
    path("<int:share_pk>/speichern/", location_views.confirm, name="location-update"),
    path("<int:share_pk>/widerrufen/", location_views.revoke, name="location-revoke"),
    path("alle-widerrufen/", location_views.revoke, name="location-revoke-all"),
]
