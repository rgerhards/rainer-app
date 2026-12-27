from django.urls import path

from . import agent, views

app_name = "investments"
urlpatterns = [
    path("", views.overview, name="overview"),
    path("stichtag/", views.bulk_valuation, name="bulk_valuation"),
    path("banken/neu/", views.institution_create, name="institution_create"),
    path("banken/<int:pk>/bearbeiten/", views.institution_edit, name="institution_edit"),
    path("banken/<int:pk>/loeschen/", views.institution_delete, name="institution_delete"),
    path("depots/neu/", views.account_create, name="account_create"),
    path("depots/<int:pk>/bearbeiten/", views.account_edit, name="account_edit"),
    path("depots/<int:pk>/loeschen/", views.account_delete, name="account_delete"),
    path("depots/<int:pk>/freigaben/", views.account_shares, name="account_shares"),
    path("depots/<int:pk>/freigaben/<int:share_id>/widerrufen/", views.account_share_revoke,
         name="account_share_revoke"),
    path("geteilt/<int:pk>/", views.shared_depot, name="shared_depot"),
    path("geteilt/<int:pk>/anlagen/<int:asset_id>/", views.shared_asset, name="shared_asset"),
    path("anlagen/neu/", views.asset_create, name="asset_create"),
    path("anlagen/<int:pk>/", views.asset_detail, name="asset_detail"),
    path("anlagen/<int:pk>/bearbeiten/", views.asset_edit, name="asset_edit"),
    path("anlagen/<int:pk>/loeschen/", views.asset_delete, name="asset_delete"),
    path("anlagen/<int:pk>/wert/", views.valuation_create, name="valuation_create"),
    path("anlagen/<int:pk>/buchung/", views.transaction_create, name="transaction_create"),
    path("anlagen/<int:pk>/nachkauf/", views.additional_purchase_create, name="additional_purchase_create"),
    path("nachkaeufe/<int:pk>/bearbeiten/", views.additional_purchase_edit, name="additional_purchase_edit"),
    path("nachkaeufe/<int:pk>/loeschen/", views.additional_purchase_delete, name="additional_purchase_delete"),
    path("werte/<int:pk>/bearbeiten/", views.valuation_edit, name="valuation_edit"),
    path("werte/<int:pk>/loeschen/", views.valuation_delete, name="valuation_delete"),
    path("buchungen/<int:pk>/bearbeiten/", views.transaction_edit, name="transaction_edit"),
    path("buchungen/<int:pk>/loeschen/", views.transaction_delete, name="transaction_delete"),
    path("import/", views.import_view, name="import"),
    path("import/<int:pk>/rueckgaengig/", views.import_undo, name="import_undo"),
    path("agent/api/anlagen/", agent.api_positions, name="agent_positions"),
    path("agent/api/import/", agent.api_import, name="agent_import"),
]
