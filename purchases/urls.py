from django.urls import path

from . import assisted_upload, price_index, views


app_name = "purchases"
urlpatterns = [
    path("", views.overview, name="overview"),
    path("importieren/", views.upload, name="upload"),
    path("importieren/chat/", assisted_upload.upload, name="assisted_upload"),
    path("belege/<int:pk>/", views.detail, name="detail"),
    path("belege/<int:pk>/pdf/", views.download, name="download"),
    path("belege/<int:pk>/neu-auswerten/", views.reparse, name="reparse"),
    path("positionen/<int:pk>/produkt/", views.map_product, name="map_product"),
    path("produktpreise/", price_index.index, name="prices"),
    path("produkte/<int:pk>/", views.product, name="product"),
]
