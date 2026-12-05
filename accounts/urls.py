from django.urls import path

from . import views, webauthn

app_name = "accounts"

urlpatterns = [
    path("", views.login_view, name="login"),
    path("abmelden/", views.logout_view, name="logout"),
    path("einmalcode/", views.claim, name="claim"),
    path("einrichten/", views.setup, name="setup"),
    path("wiederherstellen/", views.recover, name="recover"),
    path("sicherheit/", views.security, name="security"),
    path("notfall/", views.emergency, name="emergency"),
    path("yubikey/<str:purpose>/start/", webauthn.begin, name="webauthn_begin"),
    path("yubikey/<str:purpose>/abschliessen/", webauthn.complete, name="webauthn_complete"),
]
