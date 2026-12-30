from django.apps import apps
from django.urls import path

from . import assisted_upload, price_index, restaurant_views, scan_views, views


app_name = "purchases"
urlpatterns = [
    path("", views.overview, name="overview"),
    path("importieren/", views.upload, name="upload"),
    path("importieren/chat/", assisted_upload.upload, name="assisted_upload"),
    path("belege/<int:pk>/", views.detail, name="detail"),
    path("belege/<int:pk>/pdf/", views.download, name="download"),
    path("belege/<int:pk>/neu-auswerten/", views.reparse, name="reparse"),
    path("belegeingang/", scan_views.inbox, name="scan_inbox"),
    path("belegeingang/<int:pk>/", scan_views.detail, name="scan_detail"),
    path("belegeingang/<int:pk>/seiten/<int:position>/", scan_views.page_image, name="scan_page"),
    path("belegeingang/<int:pk>/verwerfen/", scan_views.discard, name="scan_discard"),
    path("restaurants/", restaurant_views.restaurants, name="restaurants"),
    path("restaurants/neu/", restaurant_views.restaurant_create, name="restaurant_create"),
    path("restaurants/<int:pk>/", restaurant_views.restaurant_edit, name="restaurant_edit"),
    path("restaurants/<int:pk>/loeschen/", restaurant_views.restaurant_delete, name="restaurant_delete"),
    path("restaurants/<int:pk>/besuche/neu/", restaurant_views.restaurant_visit, name="restaurant_visit_create"),
    path("restaurants/<int:pk>/besuche/<int:visit_pk>/", restaurant_views.restaurant_visit, name="restaurant_visit_edit"),
    path(
        "restaurants/<int:pk>/besuche/<int:visit_pk>/loeschen/",
        restaurant_views.restaurant_visit_delete, name="restaurant_visit_delete",
    ),
    path("positionen/<int:pk>/produkt/", views.map_product, name="map_product"),
    path("produktpreise/", price_index.index, name="prices"),
    path("produkte/<int:pk>/", views.product, name="product"),
]

if apps.is_installed("lunch"):
    from . import mobile_scans

    urlpatterns += [
        path("mobil/belege/", mobile_scans.collection, name="mobile_scans"),
        path("mobil/belege/<int:pk>/seiten/<int:position>/", mobile_scans.page, name="mobile_scan_page"),
    ]
