from django.urls import path

from . import detail_views, lodging, views


app_name = "vacations"
urlpatterns = [
    path("", views.overview, name="overview"),
    path("neu/", views.create, name="create"),
    path("unterkuenfte/", lodging.accommodations, name="accommodations"),
    path("unterkuenfte/neu/", lodging.accommodation_edit, name="accommodation_new"),
    path("unterkuenfte/<int:pk>/", lodging.accommodation, name="accommodation"),
    path("unterkuenfte/<int:pk>/bearbeiten/", lodging.accommodation_edit, name="accommodation_edit"),
    path("unterkuenfte/<int:pk>/loeschen/", lodging.accommodation_delete, name="accommodation_delete"),
    path("unterkuenfte/<int:pk>/zuordnen/", lodging.accommodation_assign, name="accommodation_assign"),
    path("unterkuenfte/<int:pk>/lage/", lodging.accommodation_location, name="accommodation_location"),
    path("unterkuenfte/<int:pk>/bild/", lodging.accommodation_image, name="accommodation_image"),
    path("reisen/<int:pk>/unterkunft/", lodging.link, name="link"),
    path("aufenthalt/<int:pk>/", lodging.stay, name="stay"),
    path("aufenthalt/<int:pk>/touren.json", lodging.stay_tours, name="stay_tours"),
    path("aufenthalt/<int:pk>/bearbeiten/", lodging.stay_edit, name="stay_edit"),
    path("aufenthalt/<int:pk>/profil/", lodging.profile, name="accommodation_profile"),
    path("aufenthalt/<int:pk>/foto/", lodging.accommodation_photo, name="accommodation_photo"),
    path("aufenthalt/<int:pk>/lage/", lodging.accommodation_map, name="accommodation_map"),
    path("aufenthalt/<int:pk>/neu/", lodging.invoice, name="invoice"),
    path("aufenthalt/<int:pk>/<int:invoice_pk>/", lodging.invoice, name="edit_invoice"),
    path("rechnung/<int:pk>/scan/", lodging.scan, name="scan"),
    path("weltkarte/<slug:revision>.png", views.world_map_image, name="world_map_image"),
    path("reisen/<int:pk>/", views.review, name="review"),
    path("reisen/<int:pk>/details/", detail_views.detail, name="detail"),
    path("reisen/<int:pk>/an-abreise/", detail_views.journey, name="journey"),
    path("reisen/<int:pk>/bilder/<int:photo_pk>/", detail_views.photo, name="photo"),
    path("reisen/<int:pk>/weitere/", views.review, {"additional": True}, name="additional"),
    path("quellen/<int:pk>/original/", views.original, name="original"),
]
