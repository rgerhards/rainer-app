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
    path("verwaltung/", views.login_policies, name="login_policies"),
    path("notfall/", views.emergency, name="emergency"),
    # Compatibility for already-open enrollment forms.
    path("yubikey/<str:purpose>/start/", webauthn.begin, name="webauthn_begin"),
    path("yubikey/<str:purpose>/abschliessen/", webauthn.complete, name="webauthn_complete"),
    path("passkey/<str:purpose>/start/", webauthn.begin, name="webauthn_begin"),
    path("passkey/<str:purpose>/abschliessen/", webauthn.complete, name="webauthn_complete"),
]
