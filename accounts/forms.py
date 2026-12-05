from django import forms
from django.contrib.auth.password_validation import validate_password

from .services import normalize_username


class UserID(forms.CharField):
    def __init__(self):
        super().__init__(label="User-ID", max_length=150, widget=forms.TextInput(
            attrs={"autocomplete": "username", "autocapitalize": "none"}
        ))

    def clean(self, value):
        value = normalize_username(super().clean(value))
        if not value:
            raise forms.ValidationError("Ungültige User-ID.")
        return value


class CurrentPassword(forms.CharField):
    def __init__(self, required=True):
        super().__init__(
            label="Passwort", max_length=1024, strip=False, required=required,
            widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
        )


class SecretCode(forms.CharField):
    def __init__(self, label, max_length=64):
        super().__init__(
            label=label, max_length=max_length,
            widget=forms.PasswordInput(attrs={"autocomplete": "off"}),
        )


class TotpCode(forms.RegexField):
    def __init__(self, required=True):
        super().__init__(
            regex=r"^[0-9]{6}$", label="Code aus der Authenticator-App", max_length=6,
            required=required, widget=forms.TextInput(
                attrs={"inputmode": "numeric", "autocomplete": "one-time-code"}
            ),
        )


class LoginForm(forms.Form):
    username = UserID()
    password = CurrentPassword()
    totp = TotpCode(required=False)

    def __init__(self, *args, reauth=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["totp"].required = reauth


class ClaimForm(forms.Form):
    username = UserID()
    secret = SecretCode("Einmalcode für die Einrichtung")


class RecoveryForm(forms.Form):
    username = UserID()
    secret = SecretCode("Wiederherstellungscode")
    password = CurrentPassword(required=False)
    totp = TotpCode(required=False)

    def clean(self):
        cleaned = super().clean()
        if bool(cleaned.get("password")) == bool(cleaned.get("totp")):
            raise forms.ValidationError("Gib entweder dein Passwort oder deinen App-Code ein.")
        return cleaned


class PasswordForm(forms.Form):
    password = forms.CharField(
        label="Neues Passwort", max_length=1024, strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    confirmation = forms.CharField(
        label="Passwort wiederholen", max_length=1024, strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password")
        if password and password != cleaned.get("confirmation"):
            self.add_error("confirmation", "Die Passwörter stimmen nicht überein.")
        if password:
            try:
                validate_password(password, self.user)
            except forms.ValidationError as exc:
                self.add_error("password", exc)
        return cleaned


class TotpForm(forms.Form):
    totp = TotpCode()


class EmergencyForm(forms.Form):
    username = UserID()
    confirmed = forms.BooleanField(label="Ich habe die Identität persönlich geprüft.")
