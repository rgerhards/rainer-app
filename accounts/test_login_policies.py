from cryptography.fernet import Fernet
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Account, Enrollment, RecoveryCode, SecurityEvent
from .services import console_bootstrap
from .tests import HOST, ORIGIN, PASSWORD, account_fixture, https_client, otp, password_login


@override_settings(
    ALLOWED_HOSTS=[HOST], CSRF_TRUSTED_ORIGINS=[ORIGIN],
    AUTH_FERNET_KEYS=[Fernet.generate_key().decode("ascii")],
)
class LoginPolicyTests(TestCase):
    def setUp(self):
        self.manager = account_fixture()
        self.manager.manages_installation = True
        self.manager.save(update_fields=["manages_installation"])
        self.admin = https_client()
        self.url = reverse("accounts:login_policies")
        self.login = reverse("accounts:login")
        self.assertEqual(password_login(self.admin, self.manager).status_code, 302)

    def policy(self, person, action="allow", client=None):
        return (client or self.admin).post(self.url, {
            "account": str(person.handle), "action": action, "revision": person.login_revision,
        }, secure=True)

    def test_scoped_management_and_emergency_exclusion(self):
        guest = account_fixture("jan")
        emergency = account_fixture("not-admin")
        self.assertNotContains(self.admin.get(self.url, secure=True), "not-admin")
        self.assertEqual(self.policy(emergency).status_code, 404)
        self.assertEqual(self.admin.post(self.url, {"account": "invalid", "action": "allow"}, secure=True).status_code, 400)
        ordinary = https_client()
        self.assertEqual(password_login(ordinary, guest).status_code, 302)
        self.assertEqual(self.policy(guest, client=ordinary).status_code, 403)
        self.assertNotContains(ordinary.get(reverse("app_settings"), secure=True), "Anmeldung verwalten")
        self.assertContains(self.admin.get(reverse("app_settings"), secure=True), "Anmeldung verwalten")
        session = self.admin.session
        session["auth_time"] = 0
        session.save()
        self.assertEqual(self.policy(guest).status_code, 403)
        self.assertFalse(Account.objects.filter(allow_password_only=True).exists())
        emergency.allow_password_only = True
        emergency.save(update_fields=["allow_password_only"])
        self.assertContains(password_login(https_client(), emergency, totp=""), "bestätigt")

    def test_activation_without_authenticator_then_pair_and_require_code(self):
        secret = console_bootstrap("ulrike")
        person = Account.objects.get(user__username="ulrike")
        self.assertEqual(self.policy(person).status_code, 302)
        self.assertTrue(SecurityEvent.objects.filter(actor=self.manager, subject=person, action="password_only_enabled").exists())
        client = https_client()
        payload = {"username": "ulrike", "password": secret}
        setup = reverse("accounts:setup")
        self.assertRedirects(client.post(self.login, payload, secure=True), setup, fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", client.session)
        self.assertContains(client.get(setup, secure=True), "Authenticator-App (optional)")
        client.post(setup, {"action": "password", "password": PASSWORD, "confirmation": PASSWORD}, secure=True)
        client.post(setup, {"action": "totp_start"}, secure=True)
        client.post(setup, {"action": "issue_codes"}, secure=True)
        self.assertFalse(Enrollment.objects.get().recovery_receipt)
        client.post(setup, {"action": "totp_cancel"}, secure=True)
        codes = client.post(setup, {"action": "issue_codes"}, secure=True)
        self.assertEqual(len(codes.context["codes"]), 10)
        response = client.post(setup, {"action": "activate", "confirmation": codes.context["confirmation"]}, secure=True)
        self.assertRedirects(response, self.login, fetch_redirect_response=False)
        person.refresh_from_db()
        self.assertTrue(person.user.is_active)
        self.assertFalse(person.totp)
        self.assertEqual(RecoveryCode.objects.filter(account=person).count(), 10)
        payload["password"] = PASSWORD
        self.assertContains(client.post(self.login, {**payload, "totp": "123456"}, secure=True), "bestätigt")
        self.assertEqual(client.post(self.login, payload, secure=True).status_code, 302)
        self.assertEqual(client.session["auth_method"], "password_only")
        self.policy(person, "require")
        person.refresh_from_db()
        self.assertTrue(person.password_only_allowed)  # Cannot lock out a user without a second factor.
        security = reverse("accounts:security")
        self.assertContains(client.get(security, secure=True), "Authenticator-App koppeln")
        client.post(security, {"action": "totp_start"}, secure=True)
        code = otp(client.session["pending_totp"].encode())
        client.post(security, {"action": "totp_verify", "totp": code}, secure=True)
        person.refresh_from_db()
        self.assertTrue(person.totp)
        self.policy(person, "require")
        person.refresh_from_db()
        self.assertFalse(person.password_only_allowed)
        self.assertContains(https_client().post(self.login, payload, secure=True), "bestätigt")

    def test_only_selected_person_and_no_fallback_for_invalid_codes(self):
        guest = account_fixture("ulrike")
        other = account_fixture("jan")
        client = https_client()
        self.policy(guest)
        self.policy(guest, "require")  # old form revision
        guest.refresh_from_db()
        self.assertTrue(guest.password_only_allowed)
        self.assertContains(password_login(client, guest, password="falsch", totp=""), "bestätigt")
        self.assertContains(password_login(client, other, totp=""), "bestätigt")
        self.assertContains(password_login(client, self.manager, totp=""), "bestätigt")
        self.assertEqual(password_login(client, guest, totp="").status_code, 302)
        self.assertEqual(client.session["auth_method"], "password_only")
        self.policy(guest, "require")
        guest.refresh_from_db()
        self.policy(guest)
        self.assertRedirects(client.get(reverse("home"), secure=True), self.login, fetch_redirect_response=False)
        self.assertEqual(password_login(https_client(), guest).status_code, 302)
