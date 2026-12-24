from django.urls import path

from . import cards, companion, dish_views, import_views, mobile, views


app_name = "lunch"
urlpatterns = [
    path("", views.overview, name="overview"),
    path("erfassen/", views.create, name="create"),
    path("<int:pk>/bearbeiten/", views.edit, name="edit"),
    path("<int:pk>/loeschen/", views.delete, name="delete"),
    path("<int:pk>/foto/", views.photo, name="photo"),
    path("mobil/", mobile.manage, name="mobile_manage"),
    path("mobil/rainer-lunch.apk", mobile.download, name="mobile_download"),
    path("mobil/<int:pk>/trennen/", mobile.revoke, name="mobile_revoke"),
    path("mobil/koppeln/", mobile.pair, name="mobile_pair"),
    path("mobil/heute/", companion.today, name="mobile_today"),
    path("mobil/reisen/", companion.trips, name="mobile_trips"),
    path("mobil/fahrt/", companion.drive, name="mobile_drive"),
    path("ladekarten/standort/", cards.confirm_ewe, name="card_confirm"),
    path("ladekarten/", cards.preferences, name="mobile_cards"),
    path("mobil/daten/", mobile.data, name="mobile_data"),
    path("mobil/tagebuch/", mobile.diary, name="mobile_diary"),
    path("mobil/messungen/", mobile.measurements, name="mobile_measurements"),
    path("mobil/ruhephasen/", mobile.rests, name="mobile_rests"),
    path("mobil/speichern/", mobile.save, name="mobile_save"),
    path("mobil/loeschen/", mobile.delete, name="mobile_delete"),
    path("gerichte/", dish_views.dish_list, name="dishes"),
    path("gerichte/neu/", dish_views.dish_create, name="dish_create"),
    path("gerichte/import/", import_views.dish_import, name="dish_import"),
    path("gerichte/import/<uuid:batch>/", import_views.dish_import_review, name="dish_import_review"),
    path("gerichte/import/rezept/<int:pk>/", import_views.dish_import_edit, name="dish_import_edit"),
    path("gerichte/import/rezept/<int:pk>/verwerfen/", import_views.dish_import_discard, name="dish_import_discard"),
    path("gerichte/import/rezept/<int:pk>/foto/", import_views.dish_import_photo, name="dish_import_photo"),
    path("gerichte/export.json", dish_views.dish_export_all, name="dish_export_all"),
    path("gerichte/<int:pk>/", dish_views.dish_detail, name="dish_detail"),
    path("gerichte/<int:pk>/bearbeiten/", dish_views.dish_edit, name="dish_edit"),
    path("gerichte/<int:pk>/kochen/", dish_views.dish_cook, name="dish_cook"),
    path("gerichte/<int:pk>/favorit/", dish_views.dish_favorite, name="dish_favorite"),
    path("gerichte/<int:pk>/loeschen/", dish_views.dish_delete, name="dish_delete"),
    path("gerichte/<int:pk>/export.json", dish_views.dish_export, name="dish_export"),
    path("gerichte/<int:pk>/foto/", dish_views.dish_photo, name="dish_photo"),
    path("gerichte/<int:pk>/vorschau/", dish_views.dish_photo, {"thumbnail": True}, name="dish_thumbnail"),
]
