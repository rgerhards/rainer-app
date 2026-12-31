import hashlib
import hmac
import secrets
import struct
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from base64 import b32decode
from datetime import timedelta
from unittest import skipUnless
from unittest.mock import patch

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import close_old_connections, transaction
from django.test import Client, TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone
from fido2.cose import ES256
from fido2.utils import websafe_encode
from fido2.webauthn import (
    AttestationObject, AttestedCredentialData, AuthenticatorData, CollectedClientData,
)

from .models import Account, Challenge, Enrollment, RecoveryCode, SecurityEvent, SecurityKey
from .services import console_bootstrap, digest, new_totp, totp_seed

HOST = "rainer.test"
ORIGIN = f"https://{HOST}"
PASSWORD = "eine zufaellige Kette 59382!"
UP_UV = AuthenticatorData.FLAG.UP | AuthenticatorData.FLAG.UV


def https_client(**kwargs):
    return Client(HTTP_HOST=HOST, HTTPS="on", **kwargs)


def otp(encrypted, *, step=None):
    key = b32decode(totp_seed(encrypted))
    if step is None:
        step = int(time.time()) // 30
    mac = hmac.new(key, struct.pack(">Q", step), "sha1").digest()
    offset = mac[-1] & 15
    return f"{(int.from_bytes(mac[offset : offset + 4], 'big') & 0x7FFFFFFF) % 1000000:06d}"


def account_fixture(username="rainer"):
    user = get_user_model().objects.create_user(username=username, password=PASSWORD)
    return Account.objects.create(user=user, totp=new_totp(), emergency=username == "not-admin")


def password_login(client, account, **factors):
    return client.post(reverse("accounts:login"), {
        "username": account.user.username, "password": PASSWORD,
        "totp": otp(account.totp), **factors,
    }, secure=True)


@override_settings(
    ALLOWED_HOSTS=[HOST], CSRF_TRUSTED_ORIGINS=[ORIGIN],
    AUTH_FERNET_KEYS=[Fernet.generate_key().decode("ascii")],
    WEBAUTHN_ORIGIN=ORIGIN, WEBAUTHN_RP_ID=HOST,
)
class AccountTests(TestCase):
    def setUp(self):
        self.client = https_client()

    def test_password_totp_login_rejects_reuse(self):
        account = account_fixture()
        code = otp(account.totp)
        self.assertContains(password_login(self.client, account, password="wrong", totp=code), "bestätigt")
        self.assertContains(password_login(self.client, account, totp=""), "bestätigt")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertRedirects(
            password_login(self.client, account, totp=code), reverse("home"), fetch_redirect_response=False
        )
        self.assertNotEqual(account.totp, totp_seed(account.totp).encode())
        self.assertContains(password_login(https_client(), account, totp=code), "bestätigt")
        self.assertEqual(SecurityEvent.objects.filter(action="login_password_totp").count(), 1)

    def test_ip_limit_and_csrf(self):
        account = account_fixture()
        for _ in range(8):
            self.assertContains(password_login(self.client, account, password="wrong"), "bestätigt")
        self.assertEqual(password_login(self.client, account).status_code, 429)
        strict_client = https_client(enforce_csrf_checks=True)
        self.assertEqual(password_login(strict_client, account).status_code, 403)

    def test_bootstrap_grant_is_console_issued_single_use_and_expiring(self):
        secret = console_bootstrap("rainer")
        self.assertFalse(Account.objects.get().user.is_active)
        enrollment = Enrollment.objects.get()
        self.assertEqual(enrollment.secret_hash, digest(secret))
        claim_url = reverse("accounts:claim")
        self.assertRedirects(self.client.post(claim_url, {
            "username": "rainer", "secret": secret,
        }, secure=True), reverse("accounts:setup"), fetch_redirect_response=False)
        self.assertContains(https_client().post(claim_url, {
            "username": "rainer", "secret": secret,
        }, secure=True), "ungültig")
        self.assertRedirects(self.client.get(reverse("home"), secure=True), reverse("accounts:setup"),
                             fetch_redirect_response=False)
        self.client.post(reverse("accounts:setup"), {"action": "issue_codes"}, secure=True)
        self.assertFalse(Account.objects.get().user.is_active)

        second_secret = console_bootstrap("rainer")
        Enrollment.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertContains(https_client().post(claim_url, {
            "username": "rainer", "secret": second_secret,
        }, secure=True), "abgelaufen")
        self.assertRedirects(self.client.get(reverse("home"), secure=True), reverse("accounts:login"),
                             fetch_redirect_response=False)

    def test_initial_password_opens_only_enrollment_and_cannot_be_reused(self):
        secret = console_bootstrap("rainer")
        login_url = reverse("accounts:login")
        setup_url = reverse("accounts:setup")
        payload = {"username": "rainer", "password": secret}
        self.assertContains(self.client.post(login_url, {**payload, "password": "wrong"}, secure=True),
                            "bestätigt")
        self.assertIsNone(Enrollment.objects.get().claimed_at)
        self.assertRedirects(self.client.post(login_url, payload, secure=True), setup_url,
                             fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertRedirects(self.client.get(reverse("home"), secure=True), setup_url,
                             fetch_redirect_response=False)
        self.assertContains(https_client().post(login_url, payload, secure=True), "bestätigt")
        self.assertContains(https_client().post(reverse("accounts:claim"), {
            "username": "rainer", "secret": secret,
        }, secure=True), "ungültig")
        self.assertContains(self.client.post(setup_url, {
            "action": "password", "password": secret, "confirmation": secret,
        }, secure=True), "persönliches Passwort")
        self.assertEqual(Enrollment.objects.get().password, "")
        self.assertFalse(Account.objects.get().user.is_active)

    def test_initial_password_cannot_claim_expired_or_existing_account_reset(self):
        login_url = reverse("accounts:login")
        secret = console_bootstrap("pending")
        Enrollment.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertContains(self.client.post(login_url, {
            "username": "pending", "password": secret,
        }, secure=True), "bestätigt")
        self.assertIsNone(Enrollment.objects.get().claimed_at)

        account_fixture()
        secret = console_bootstrap("rainer")
        self.assertContains(self.client.post(login_url, {
            "username": "rainer", "password": secret,
        }, secure=True), "bestätigt")
        self.assertIsNone(Enrollment.objects.get(account__user__username="rainer").claimed_at)
        self.assertRedirects(self.client.post(reverse("accounts:claim"), {
            "username": "rainer", "secret": secret,
        }, secure=True), reverse("accounts:setup"), fetch_redirect_response=False)

    def test_recovery_requires_remaining_factor_and_consumes_code(self):
        account = account_fixture()
        code = secrets.token_urlsafe(24)
        RecoveryCode.objects.create(account=account, code_hash=digest(code))
        password_login(self.client, account)
        recover_url = reverse("accounts:recover")
        browser = https_client()
        payload = {"username": "rainer", "secret": code}
        self.assertContains(browser.post(recover_url, {**payload, "password": "wrong"}, secure=True),
                            "bestätigt")
        self.assertIsNone(RecoveryCode.objects.get().used_at)
        self.assertRedirects(browser.post(recover_url, {**payload, "password": PASSWORD}, secure=True),
                             reverse("accounts:setup"), fetch_redirect_response=False)
        self.assertIsNotNone(RecoveryCode.objects.get().used_at)
        self.assertContains(https_client().post(recover_url, {
            **payload, "password": PASSWORD,
        }, secure=True), "bestätigt")
        self.assertRedirects(self.client.get(reverse("home"), secure=True), reverse("accounts:login"),
                             fetch_redirect_response=False)

    def test_password_totp_cannot_change_password_or_totp(self):
        account = account_fixture()
        password_login(self.client, account)
        security_url = reverse("accounts:security")
        self.assertEqual(self.client.post(security_url, {
            "action": "password", "password": "unbenutztes Passwort 0187",
            "confirmation": "unbenutztes Passwort 0187",
        }, secure=True).status_code, 403)
        self.assertEqual(self.client.post(security_url, {
            "action": "totp_start",
        }, secure=True).status_code, 403)
        self.assertTrue(get_user_model().objects.get(pk=account.user_id).check_password(PASSWORD))

    def test_lost_only_key_can_be_revoked_with_password_and_totp(self):
        account = account_fixture()
        key = SecurityKey.objects.create(
            account=account, credential=b"test key", credential_hash=digest("test key"),
            label="Lost key", tested_at=timezone.now(),
        )
        password_login(self.client, account)
        self.assertRedirects(self.client.post(reverse("accounts:security"), {
            "action": "revoke_key", "key": str(key.pk),
        }, secure=True), reverse("accounts:login"), fetch_redirect_response=False)
        key.refresh_from_db()
        self.assertTrue(key.revoked)
        self.assertRedirects(self.client.get(reverse("home"), secure=True), reverse("accounts:login"),
                             fetch_redirect_response=False)

    def test_not_admin_permissions_and_session_revocation(self):
        account = account_fixture()
        admin = account_fixture("not-admin")
        password_login(self.client, account)
        emergency_client = https_client()
        self.assertRedirects(password_login(emergency_client, admin), reverse("accounts:emergency"),
                             fetch_redirect_response=False)
        self.assertRedirects(emergency_client.get(reverse("home"), secure=True),
                             reverse("accounts:emergency"), fetch_redirect_response=False)
        self.assertEqual(emergency_client.post(reverse("dashboard_settings"), secure=True).status_code, 403)
        self.assertEqual(self.client.get(reverse("accounts:emergency"), secure=True).status_code, 403)

        emergency_url = reverse("accounts:emergency")
        data = {"username": "rainer", "confirmed": "on", "action": "sessions"}
        self.assertContains(emergency_client.post(emergency_url, data, secure=True), "widerrufen")
        self.assertRedirects(self.client.get(reverse("home"), secure=True), reverse("accounts:login"),
                             fetch_redirect_response=False)
        self.assertContains(emergency_client.post(emergency_url, {
            **data, "username": "not-admin", "action": "reset",
        }, secure=True), "nicht bearbeitet")

        session = emergency_client.session
        session["auth_time"] = 0
        session.save()
        self.assertEqual(emergency_client.post(emergency_url, data, secure=True).status_code, 403)


class VirtualAuthenticator:
    """Software fixture for server-side WebAuthn ceremony validation."""

    def __init__(self):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.raw_id = secrets.token_bytes(32)
        self.rp_hash = hashlib.sha256(HOST.encode()).digest()

    def credential_data(self, aaguid):
        return AttestedCredentialData.create(
            aaguid, self.raw_id, ES256.from_cryptography_key(self.key.public_key())
        )

    def result(self, options, response):
        credential_id = websafe_encode(self.raw_id)
        return {"challenge_id": options["challenge_id"], "credential": {
            "id": credential_id, "rawId": credential_id, "type": "public-key", "response": response,
        }}

    def registration(self, options, *, origin=ORIGIN, aaguid=bytes(16), flags=UP_UV):
        client_data = CollectedClientData.create(
            CollectedClientData.TYPE.CREATE, options["publicKey"]["challenge"], origin
        )
        data = AuthenticatorData.create(
            self.rp_hash, flags | AuthenticatorData.FLAG.AT, 0, self.credential_data(aaguid)
        )
        attestation = AttestationObject.create("none", data, {})
        return self.result(options, {"attestationObject": websafe_encode(attestation),
                                     "clientDataJSON": client_data.b64})

    def assertion(self, options, *, counter, flags=UP_UV, rp_hash=None, user_handle=None, origin=ORIGIN):
        client_data = CollectedClientData.create(
            CollectedClientData.TYPE.GET, options["publicKey"]["challenge"], origin
        )
        data = AuthenticatorData.create(rp_hash or self.rp_hash, flags, counter)
        signature = self.key.sign(data + client_data.hash, ec.ECDSA(hashes.SHA256()))
        return self.result(options, {
            "clientDataJSON": client_data.b64, "authenticatorData": websafe_encode(data),
            "signature": websafe_encode(signature), "userHandle": user_handle,
        })


@override_settings(
    ALLOWED_HOSTS=[HOST], AUTH_FERNET_KEYS=[Fernet.generate_key().decode("ascii")],
    WEBAUTHN_ORIGIN=ORIGIN, WEBAUTHN_RP_ID=HOST,
)
class WebAuthnTests(TestCase):
    def setUp(self):
        self.client = https_client()
        self.device = VirtualAuthenticator()
        self.claim_enrollment("rainer", self.client)

    def claim_enrollment(self, username, browser):
        secret = console_bootstrap(username)
        self.assertRedirects(browser.post(reverse("accounts:login"), {
            "username": username, "password": secret,
        }, secure=True), reverse("accounts:setup"), fetch_redirect_response=False)

    def setup_post(self, action, browser=None, **data):
        return (browser or self.client).post(
            reverse("accounts:setup"), {"action": action, **data}, secure=True,
        )

    def begin(self, purpose, payload=None, browser=None):
        response = (browser or self.client).post(
            reverse("accounts:webauthn_begin", args=[purpose]), payload or {},
            secure=True, content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        assert response.json()["publicKey"]
        return response.json()

    def complete(self, purpose, payload, browser=None):
        return (browser or self.client).post(
            reverse("accounts:webauthn_complete", args=[purpose]), payload,
            secure=True, content_type="application/json",
        )

    def test_registration_requests_a_device_bound_security_key_without_attestation(self):
        options = self.begin("register", {"label": "Schlüssel"})
        self.assertEqual(options["publicKey"]["attestation"], "none")
        selection = options["publicKey"]["authenticatorSelection"]
        self.assertEqual(selection["authenticatorAttachment"], "cross-platform")
        self.assertEqual(selection["residentKey"], "required")
        self.assertEqual(selection["userVerification"], "required")

        payload = self.device.registration(options, aaguid=uuid.uuid4().bytes)
        self.assertEqual(self.complete("register", payload).status_code, 200)
        self.assertEqual(SecurityKey.objects.get().credential_hash, digest(self.device.raw_id))

    def test_registration_rejects_wrong_origin_and_consumes_challenge(self):
        options = self.begin("register", {"label": "Schlüssel"})
        payload = self.device.registration(options, origin="https://other.example")
        invalid = self.complete("register", payload)
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(invalid.json()["code"], "rejected")
        self.assertEqual(SecurityKey.objects.count(), 0)
        repeated = self.complete("register", self.device.registration(options))
        self.assertEqual(repeated.status_code, 400)
        self.assertEqual(repeated.json()["code"], "challenge_unavailable")

    def test_registration_rejects_backup_eligibility_and_requires_user_verification(self):
        for flags in (UP_UV | AuthenticatorData.FLAG.BE, AuthenticatorData.FLAG.UP):
            with self.subTest(flags=flags):
                options = self.begin("register", {"label": "Schlüssel"})
                payload = self.device.registration(options, flags=flags)
                self.assertEqual(self.complete("register", payload).status_code, 400)
        self.assertEqual(SecurityKey.objects.count(), 0)

    def test_synced_passkey_can_be_registered_verified_and_used_for_login(self):
        account = account_fixture("existing-user")
        browser = https_client()
        self.assertRedirects(password_login(browser, account), reverse("home"),
                             fetch_redirect_response=False)
        security_url = reverse("accounts:security")
        self.assertContains(browser.get(security_url, secure=True), "Passkey registrieren")

        options = self.begin("register", {"label": "Passwortmanager", "kind": "passkey"}, browser)
        selection = options["publicKey"]["authenticatorSelection"]
        self.assertNotIn("authenticatorAttachment", selection)
        self.assertEqual(selection["residentKey"], "required")
        self.assertEqual(selection["userVerification"], "required")

        eligible = UP_UV | AuthenticatorData.FLAG.BE
        backed_up = eligible | AuthenticatorData.FLAG.BS
        response = self.complete("register", self.device.registration(options, flags=eligible), browser)
        self.assertEqual(response.status_code, 200, response.content)
        key = SecurityKey.objects.get(account=account)
        self.assertTrue(key.backup_eligible)
        self.assertIsNone(key.tested_at)
        destination = f"{security_url}?pruefen={key.pk}"
        self.assertEqual(response.json(), {"redirect": destination})
        security = browser.get(destination, secure=True)
        self.assertContains(security, "Prüfe „Passwortmanager“ jetzt")
        self.assertContains(security, 'id="schluessel-pruefen" autofocus', count=1)
        self.assertContains(security, "Passkey prüfen")
        self.assertContains(security, "Synchronisierbarer Passkey")
        handle = websafe_encode(account.handle.bytes)

        login_browser = https_client()
        options = self.begin("login", browser=login_browser)
        pending = self.device.assertion(options, counter=0, flags=backed_up, user_handle=handle)
        self.assertEqual(self.complete("login", pending, login_browser).status_code, 400)
        self.assertNotIn("_auth_user_id", login_browser.session)

        options = self.begin("test", {"key": key.pk}, browser)
        check = self.device.assertion(options, counter=10, flags=backed_up, user_handle=handle)
        self.assertEqual(self.complete("test", check, browser).json(), {"redirect": reverse("accounts:login")})
        key.refresh_from_db()
        self.assertIsNotNone(key.tested_at)

        for flags in (UP_UV, UP_UV | AuthenticatorData.FLAG.BS,
                      AuthenticatorData.FLAG.UP | AuthenticatorData.FLAG.BE):
            with self.subTest(flags=flags):
                options = self.begin("login", browser=login_browser)
                invalid = self.device.assertion(options, counter=11, flags=flags, user_handle=handle)
                self.assertEqual(self.complete("login", invalid, login_browser).status_code, 400)
                self.assertNotIn("_auth_user_id", login_browser.session)

        # Another copy can use a smaller counter and report a changed backup state.
        options = self.begin("login", browser=login_browser)
        self.assertFalse(options["publicKey"].get("allowCredentials"))
        signed = self.device.assertion(options, counter=0, flags=eligible, user_handle=handle)
        self.assertEqual(self.complete("login", signed, login_browser).json(), {"redirect": reverse("home")})
        self.assertEqual(login_browser.session["auth_method"], "passkey")
        self.assertTrue(account.security_events.filter(action="login_passkey").exists())
        self.assertContains(login_browser.get(security_url, secure=True), "Passwort ändern")
        self.assertEqual(self.complete("login", signed, login_browser).json()["code"],
                         "challenge_unavailable")

    def test_synced_registration_rejects_a_device_bound_credential_and_invalid_backup_flags(self):
        for flags in (UP_UV, UP_UV | AuthenticatorData.FLAG.BS,
                      AuthenticatorData.FLAG.UP | AuthenticatorData.FLAG.BE):
            with self.subTest(flags=flags):
                options = self.begin("register", {"label": "Passkey", "kind": "passkey"})
                payload = self.device.registration(options, flags=flags)
                self.assertEqual(self.complete("register", payload).status_code, 400)
        self.assertFalse(SecurityKey.objects.exists())

    @skipUnless(apps.is_installed("lunch"), "requires mobile device pairing")
    def test_verifying_an_additional_key_keeps_current_paired_tokens(self):
        from lunch.mobile import _digest, _lock_device_account
        from lunch.models import MobileDevice

        account = account_fixture("existing-user")
        account.epoch = 1
        account.save(update_fields=["epoch"])
        existing_key = VirtualAuthenticator()
        SecurityKey.objects.create(
            account=account, label="Bestehender Schlüssel",
            credential=bytes(existing_key.credential_data(uuid.uuid4().bytes)),
            credential_hash=digest(existing_key.raw_id), tested_at=timezone.now(),
        )
        browser = https_client()
        self.assertRedirects(password_login(browser, account), reverse("home"),
                             fetch_redirect_response=False)

        now = timezone.now()
        token, stale_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        paired = MobileDevice.objects.create(
            account=account, account_epoch=account.epoch,
            token_digest=_digest("token", token), paired_at=now - timedelta(hours=1),
            expires_at=now - timedelta(minutes=50),
        )
        stale = MobileDevice.objects.create(
            account=account, account_epoch=account.epoch - 1,
            token_digest=_digest("token", stale_token), paired_at=now - timedelta(days=1),
            expires_at=now - timedelta(hours=23),
        )
        code = "ABCDE23456"
        pending = MobileDevice.objects.create(
            account=account, account_epoch=account.epoch,
            code_digest=_digest("code", code), expires_at=now + timedelta(minutes=10),
        )
        api = https_client()
        modules_url = reverse("lunch:mobile_modules")
        headers = {"Authorization": f"Bearer {token}"}
        self.assertEqual(api.get(modules_url, secure=True, headers=headers).status_code, 200)

        options = self.begin("register", {"label": "Zusätzlicher Schlüssel"}, browser)
        self.assertEqual(self.complete("register", self.device.registration(options), browser).status_code, 200)
        key = account.securitykey_set.get(tested_at__isnull=True)
        options = self.begin("test", {"key": key.pk}, browser)
        assertion = self.device.assertion(options, counter=1, user_handle=websafe_encode(account.handle.bytes))
        verified = self.complete("test", assertion, browser)
        self.assertEqual(verified.json(), {"redirect": reverse("accounts:login")})
        self.assertRedirects(browser.get(reverse("accounts:security"), secure=True), reverse("accounts:login"),
                             fetch_redirect_response=False)

        account.refresh_from_db()
        self.assertEqual(account.epoch, 2)
        self.assertEqual(api.get(modules_url, secure=True, headers=headers).status_code, 200)
        self.assertEqual(api.get(
            modules_url, secure=True, headers={"Authorization": f"Bearer {stale_token}"},
        ).status_code, 401)
        self.assertEqual(api.post(
            reverse("lunch:mobile_pair"), {"code": code}, secure=True, content_type="application/json",
        ).status_code, 401)
        # A request authenticated before verification must be able to finish its write.
        with transaction.atomic():
            self.assertEqual(_lock_device_account(paired), account)
            self.assertIsNone(_lock_device_account(stale))
        pending.refresh_from_db()
        self.assertEqual(pending.account_epoch, 1)

    def test_emergency_account_only_accepts_device_bound_security_keys(self):
        account = account_fixture("not-admin")
        browser = https_client()
        self.assertRedirects(password_login(browser, account), reverse("accounts:emergency"),
                             fetch_redirect_response=False)
        security = browser.get(reverse("accounts:security"), secure=True)
        self.assertNotContains(security, "Passkey registrieren")
        begin = browser.post(
            reverse("accounts:webauthn_begin", args=["register"]),
            {"label": "Passkey", "kind": "passkey"},
            secure=True, content_type="application/json",
        )
        self.assertEqual(begin.status_code, 403)

        flags = UP_UV | AuthenticatorData.FLAG.BE | AuthenticatorData.FLAG.BS
        options = self.begin("register", {"label": "Schlüssel"}, browser)
        payload = self.device.registration(options, flags=flags)
        self.assertEqual(self.complete("register", payload, browser).status_code, 400)
        self.assertFalse(account.securitykey_set.exists())

        # Enforce the emergency policy when verifying an assertion as well.
        SecurityKey.objects.create(
            account=account, label="Nicht zulässiger Passkey", backup_eligible=True,
            credential=bytes(self.device.credential_data(bytes(16))),
            credential_hash=digest(self.device.raw_id), tested_at=timezone.now(),
        )
        login_browser = https_client()
        options = self.begin("login", browser=login_browser)
        payload = self.device.assertion(
            options, counter=0, flags=flags, user_handle=websafe_encode(account.handle.bytes),
        )
        self.assertEqual(self.complete("login", payload, login_browser).status_code, 400)
        self.assertNotIn("_auth_user_id", login_browser.session)

    def test_existing_key_login_preserves_backup_and_counter_checks(self):
        account = account_fixture("existing-user")
        key = SecurityKey.objects.create(
            account=account, label="Bestehender Schlüssel",
            credential=bytes(self.device.credential_data(uuid.uuid4().bytes)),
            credential_hash=digest(self.device.raw_id), counter=3, tested_at=timezone.now(),
        )
        handle = websafe_encode(account.handle.bytes)
        browser = https_client()

        for counter, flags in ((3, UP_UV), (4, UP_UV | AuthenticatorData.FLAG.BE)):
            with self.subTest(counter=counter, flags=flags):
                options = self.begin("login", browser=browser)
                payload = self.device.assertion(options, counter=counter, flags=flags, user_handle=handle)
                self.assertEqual(self.complete("login", payload, browser=browser).status_code, 400)
                self.assertNotIn("_auth_user_id", browser.session)
                key.refresh_from_db()
                self.assertEqual(key.counter, 3)

        options = self.begin("login", browser=browser)
        payload = self.device.assertion(options, counter=4, user_handle=handle)
        self.assertEqual(self.complete("login", payload, browser=browser).status_code, 200)
        key.refresh_from_db()
        self.assertEqual(key.counter, 4)

    def test_key_check_uses_discovery_and_still_requires_the_selected_key(self):
        registration = self.begin("register", {"label": "Schlüssel"})
        self.assertEqual(self.complete("register", self.device.registration(registration)).status_code, 200)
        key = SecurityKey.objects.get()
        handle = websafe_encode(key.account.handle.bytes)

        other = VirtualAuthenticator()
        other_registration = self.begin("register", {"label": "Anderer Schlüssel"})
        response = self.complete("register", other.registration(other_registration))
        self.assertEqual(response.status_code, 200, response.content)
        other_key = SecurityKey.objects.get(credential_hash=digest(other.raw_id))
        setup_url = reverse("accounts:setup")
        destination = f"{setup_url}?pruefen={other_key.pk}"
        self.assertEqual(response.json(), {"redirect": destination})
        setup = self.client.get(destination, secure=True)
        self.assertContains(setup, "Prüfe „Anderer Schlüssel“ jetzt")
        self.assertNotContains(setup, "Prüfe „Schlüssel“ jetzt")
        self.assertContains(setup, 'id="schluessel-pruefen" autofocus', count=1)
        self.assertContains(setup, "Sicherheitsschlüssel prüfen", count=2)
        self.assertNotContains(self.client.get(setup_url, secure=True), 'id="schluessel-pruefen"')

        for device, supplied_handle in ((self.device, None), (other, handle)):
            with self.subTest(device=device, handle=supplied_handle):
                options = self.begin("test", {"key": key.pk})
                self.assertFalse(options["publicKey"].get("allowCredentials"))
                self.assertEqual(options["publicKey"]["userVerification"], "required")
                payload = device.assertion(options, counter=1, user_handle=supplied_handle)
                response = self.complete("test", payload)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], "rejected")
                self.assertFalse(SecurityKey.objects.filter(tested_at__isnull=False).exists())
                self.assertFalse(SecurityKey.objects.exclude(counter=0).exists())

        options = self.begin("test", {"key": key.pk})
        payload = self.device.assertion(options, counter=1, user_handle=handle)
        self.assertEqual(self.complete("test", payload).status_code, 200)
        self.assertEqual(list(SecurityKey.objects.filter(tested_at__isnull=False)), [key])

    def test_key_only_login_rejects_invalid_assertions_without_identifying_the_cause(self):
        account = account_fixture("existing-user")
        key = SecurityKey.objects.create(
            account=account, label="Bestehender Schlüssel",
            credential=bytes(self.device.credential_data(uuid.uuid4().bytes)),
            credential_hash=digest(self.device.raw_id), tested_at=timezone.now(),
        )
        handle = websafe_encode(account.handle.bytes)
        browser = https_client()
        attempts = [
            (self.device, {"user_handle": None}),
            (self.device, {"user_handle": websafe_encode(uuid.uuid4().bytes)}),
            (self.device, {"flags": AuthenticatorData.FLAG.UP}),
            (self.device, {"origin": "https://other.example"}),
            (VirtualAuthenticator(), {}),
        ]
        for device, assertion_options in attempts:
            with self.subTest(options=assertion_options):
                options = self.begin("login", browser=browser)
                arguments = {"user_handle": handle, **assertion_options}
                payload = device.assertion(options, counter=1, **arguments)
                response = self.complete("login", payload, browser=browser)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), {
                    "code": "rejected", "error": "Sicherheitsschlüssel-Vorgang fehlgeschlagen.",
                })
                self.assertNotIn("_auth_user_id", browser.session)
                key.refresh_from_db()
                self.assertEqual(key.counter, 0)

        options = self.begin("login", browser=browser)
        self.assertFalse(options["publicKey"].get("allowCredentials"))
        self.assertEqual(options["publicKey"]["rpId"], HOST)
        self.assertEqual(options["publicKey"]["timeout"], 90_000)
        payload = self.device.assertion(options, counter=1, user_handle=handle)
        Challenge.objects.filter(pk=options["challenge_id"]).update(expires_at=timezone.now())
        response = self.complete("login", payload, browser=browser)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "challenge_unavailable")
        self.assertNotIn("_auth_user_id", browser.session)

    def test_personal_enrollment_without_key_then_register_key(self):
        self.setup_post("totp_start")
        enrollment = Enrollment.objects.get()
        verification = self.setup_post("totp_verify", totp=otp(enrollment.totp))
        self.assertRedirects(verification, reverse("accounts:setup"), fetch_redirect_response=False)
        self.assertIsNone(self.setup_post("issue_codes").context.get("codes"))

        self.setup_post("password", password=PASSWORD, confirmation=PASSWORD)
        # Replacing the seed invalidates the earlier verification.
        self.setup_post("totp_start")
        self.assertIsNone(self.setup_post("issue_codes").context.get("codes"))
        enrollment = Enrollment.objects.get()
        previous_step = int(time.time()) // 30 - 1
        with patch("accounts.services.time") as service_time:
            service_time.time.return_value = previous_step * 30
            self.setup_post("totp_verify", totp=otp(enrollment.totp, step=previous_step))

        self.assertEqual(self.setup_post("activate").status_code, 200)
        self.assertFalse(Account.objects.get().user.is_active)
        receipt = self.setup_post("issue_codes")
        self.assertContains(receipt, "Wiederherstellungscodes")
        self.assertEqual(self.setup_post("activate", confirmation="invalid").status_code, 200)
        self.assertFalse(Account.objects.get().user.is_active)
        self.assertFalse(RecoveryCode.objects.exists())

        response = self.setup_post("activate", confirmation=receipt.context["confirmation"])
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertEqual(set(RecoveryCode.objects.values_list("code_hash", flat=True)),
                         {digest(code) for code in receipt.context["codes"]})
        self.assertFalse(SecurityKey.objects.exists())

        account = Account.objects.get()
        response = password_login(self.client, account)
        self.assertRedirects(response, reverse("home"), fetch_redirect_response=False)

        options = self.begin("register", {"label": "Schlüssel"})
        self.assertEqual(self.complete("register", self.device.registration(options)).status_code, 200)
        key = SecurityKey.objects.get()
        self.assertIsNone(key.enrollment_id)
        options = self.begin("test", {"key": key.pk})
        response = self.complete("test", self.device.assertion(
            options, counter=1, user_handle=websafe_encode(account.handle.bytes),
        ))
        self.assertEqual(response.status_code, 200, response.content)
        key.refresh_from_db()
        self.assertIsNotNone(key.tested_at)

    def test_personal_enrollment_keeps_pending_key_until_verified_in_security(self):
        enrollment = Enrollment.objects.get()
        account = enrollment.account
        old_device = VirtualAuthenticator()
        old_key = SecurityKey.objects.create(
            account=account, label="Alter Schlüssel", tested_at=timezone.now(),
            credential=bytes(old_device.credential_data(uuid.uuid4().bytes)),
            credential_hash=digest(old_device.raw_id),
        )
        self.setup_post("password", password=PASSWORD, confirmation=PASSWORD)
        self.setup_post("totp_start")
        enrollment.refresh_from_db()
        previous_step = int(time.time()) // 30 - 1
        with patch("accounts.services.time") as service_time:
            service_time.time.return_value = previous_step * 30
            self.setup_post("totp_verify", totp=otp(enrollment.totp, step=previous_step))

        label = "Neuer Schlüssel"
        options = self.begin("register", {"label": label})
        self.assertEqual(self.complete("register", self.device.registration(options)).status_code, 200)
        key = SecurityKey.objects.get(enrollment=enrollment)
        self.assertContains(self.client.get(reverse("accounts:setup"), secure=True),
                            "Registriert – Prüfung ausstehend")

        receipt = self.setup_post("issue_codes")
        self.assertContains(receipt, "nach der Aktivierung mit Passwort und App-Code")
        activation = self.setup_post("activate", confirmation=receipt.context["confirmation"])
        self.assertRedirects(activation, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertFalse(Enrollment.objects.filter(pk=enrollment.pk).exists())
        key.refresh_from_db()
        old_key.refresh_from_db()
        self.assertIsNone(key.enrollment_id)
        self.assertIsNone(key.tested_at)
        self.assertFalse(key.revoked)
        self.assertTrue(old_key.revoked)

        key_browser = https_client()
        handle = websafe_encode(account.handle.bytes)
        options = self.begin("login", browser=key_browser)
        assertion = self.device.assertion(options, counter=1, user_handle=handle)
        self.assertEqual(self.complete("login", assertion, browser=key_browser).status_code, 400)
        self.assertNotIn("_auth_user_id", key_browser.session)

        account.refresh_from_db()
        self.assertRedirects(password_login(self.client, account), reverse("home"),
                             fetch_redirect_response=False)
        security = self.client.get(reverse("accounts:security"), secure=True)
        self.assertContains(security, label)
        self.assertContains(security, "Registriert – Prüfung ausstehend")
        self.assertContains(security, 'data-webauthn="test"')
        self.assertNotContains(security, old_key.label)
        options = self.begin("test", {"key": key.pk})
        checked = self.complete("test", self.device.assertion(options, counter=2, user_handle=handle))
        self.assertEqual(checked.json(), {"redirect": reverse("accounts:login")})
        key.refresh_from_db()
        self.assertIsNotNone(key.tested_at)

        options = self.begin("login", browser=key_browser)
        assertion = self.device.assertion(options, counter=3, user_handle=handle)
        login = self.complete("login", assertion, browser=key_browser)
        self.assertEqual(login.json(), {"redirect": reverse("home")})
        security = key_browser.get(reverse("accounts:security"), secure=True)
        self.assertContains(security, "Bestätigt")
        self.assertNotContains(security, "Prüfung ausstehend")

    def test_emergency_enrollment_requires_two_tested_keys(self):
        browser = https_client()
        self.claim_enrollment("not-admin", browser)
        account = Account.objects.get(emergency=True)
        self.setup_post("password", browser, password=PASSWORD, confirmation=PASSWORD)
        self.setup_post("totp_start", browser)
        self.setup_post("totp_verify", browser, totp=otp(Enrollment.objects.get(account=account).totp))
        self.assertIsNone(self.setup_post("issue_codes", browser).context.get("codes"))

        for label in ("Erster Schlüssel", "Zweiter Schlüssel"):
            device = VirtualAuthenticator()
            options = self.begin("register", {"label": label}, browser)
            response = self.complete("register", device.registration(options), browser)
            self.assertEqual(response.status_code, 200, response.content)
            self.assertIsNone(self.setup_post("issue_codes", browser).context.get("codes"))
            key = SecurityKey.objects.get(account=account, label=label)
            options = self.begin("test", {"key": key.pk}, browser)
            response = self.complete("test", device.assertion(
                options, counter=1, user_handle=websafe_encode(account.handle.bytes),
            ), browser)
            self.assertEqual(response.status_code, 200, response.content)

        receipt = self.setup_post("issue_codes", browser)
        self.assertContains(receipt, "Wiederherstellungscodes")
        self.assertEqual(self.setup_post("activate", browser, confirmation="invalid").status_code, 200)
        account.user.refresh_from_db()
        self.assertFalse(account.user.is_active)
        response = self.setup_post("activate", browser, confirmation=receipt.context["confirmation"])
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        account.user.refresh_from_db()
        self.assertTrue(account.user.is_active)
        self.assertEqual(account.securitykey_set.filter(
            enrollment__isnull=True, tested_at__isnull=False, revoked=False,
        ).count(), 2)

    def test_complete_enrollment_then_security_key_login(self):
        self.setup_post("password", password=PASSWORD, confirmation=PASSWORD)
        self.setup_post("totp_start")
        self.setup_post("totp_verify", totp=otp(Enrollment.objects.get().totp))

        options = self.begin("register", {"label": "Schlüssel"})
        response = self.complete("register", self.device.registration(options))
        self.assertEqual(response.status_code, 200, response.content)
        key = SecurityKey.objects.get()
        handle = websafe_encode(key.account.handle.bytes)
        self.assertIsNone(key.tested_at)

        options = self.begin("test", {"key": key.pk})
        self.assertEqual(self.complete("test", self.device.assertion(
            options, counter=1, flags=AuthenticatorData.FLAG.UP, user_handle=handle,
        )).status_code, 400)
        options = self.begin("test", {"key": key.pk})
        response = self.complete("test", self.device.assertion(options, counter=1, user_handle=handle))
        self.assertEqual(response.status_code, 200, response.content)

        response = self.setup_post("issue_codes")
        self.assertContains(response, "Wiederherstellungscodes")
        codes = response.context["codes"]
        self.assertFalse(Account.objects.get().user.is_active)
        self.assertFalse(RecoveryCode.objects.exists())
        activate = self.setup_post("activate", confirmation=response.context["confirmation"])
        self.assertRedirects(activate, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertEqual(set(RecoveryCode.objects.values_list("code_hash", flat=True)),
                         {digest(code) for code in codes})
        self.assertTrue(Account.objects.get().user.is_active)
        self.assertTrue(Account.objects.get().user.password.startswith("argon2$"))

        options = self.begin("login")
        assertion = self.device.assertion(options, counter=2, rp_hash=bytes(32), user_handle=handle)
        self.assertEqual(self.complete("login", assertion).status_code, 400)
        options = self.begin("login")
        assertion = self.device.assertion(options, counter=2, user_handle=handle)
        self.assertEqual(self.complete("login", assertion, browser=https_client()).status_code, 400)
        response = self.complete("login", assertion)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), {"redirect": reverse("home")})
        self.assertEqual(self.complete("login", assertion).status_code, 400)
        revoke = self.client.post(reverse("accounts:security"), {
            "action": "revoke_key", "key": str(key.pk),
        }, secure=True)
        self.assertEqual(revoke.status_code, 403)
        key.refresh_from_db()
        self.assertFalse(key.revoked)

        second_browser = https_client()
        options = self.begin("login", browser=second_browser)
        second_assertion = self.device.assertion(options, counter=3, user_handle=handle)
        self.assertEqual(self.complete("login", second_assertion, browser=second_browser).status_code, 200)
        new_password = "ein anderes zufaelliges Passwort 83102!"
        change = self.client.post(reverse("accounts:security"), {
            "action": "password", "password": new_password, "confirmation": new_password,
        }, secure=True)
        self.assertRedirects(change, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertTrue(get_user_model().objects.get(username="rainer").check_password(new_password))
        self.assertRedirects(second_browser.get(reverse("home"), secure=True),
                             reverse("accounts:login"), fetch_redirect_response=False)


@override_settings(ALLOWED_HOSTS=[HOST], AUTH_FERNET_KEYS=[Fernet.generate_key().decode("ascii")])
@skipUnlessDBFeature("has_select_for_update")
class ConcurrentAccountTests(TransactionTestCase):
    def parallel_post(self, url, payload):
        barrier = Barrier(2, timeout=10)

        def post():
            close_old_connections()
            try:
                client = https_client()
                barrier.wait()
                return client.post(url, payload, secure=True).status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = [pool.submit(post), pool.submit(post)]
            return sorted(result.result(timeout=30) for result in responses)

    def test_only_one_parallel_bootstrap_claim_succeeds(self):
        secret = console_bootstrap("rainer")
        self.assertEqual(self.parallel_post(reverse("accounts:claim"), {
            "username": "rainer", "secret": secret,
        }), [200, 302])
        self.assertEqual(SecurityEvent.objects.filter(action="bootstrap_claimed").count(), 1)

    def test_only_one_parallel_initial_password_login_succeeds(self):
        secret = console_bootstrap("rainer")
        self.assertEqual(self.parallel_post(reverse("accounts:login"), {
            "username": "rainer", "password": secret,
        }), [200, 302])
        self.assertEqual(SecurityEvent.objects.filter(action="bootstrap_claimed").count(), 1)

    def test_only_one_parallel_totp_login_succeeds(self):
        account = account_fixture()
        self.assertEqual(self.parallel_post(reverse("accounts:login"), {
            "username": "rainer", "password": PASSWORD, "totp": otp(account.totp),
        }), [200, 302])
        self.assertEqual(SecurityEvent.objects.filter(action="login_password_totp").count(), 1)

    def test_only_one_parallel_recovery_succeeds(self):
        account = account_fixture()
        code = secrets.token_urlsafe(24)
        RecoveryCode.objects.create(account=account, code_hash=digest(code))
        self.assertEqual(self.parallel_post(reverse("accounts:recover"), {
            "username": "rainer", "secret": code, "password": PASSWORD,
        }), [200, 302])
        self.assertIsNotNone(RecoveryCode.objects.get().used_at)
        self.assertEqual(SecurityEvent.objects.filter(action="recovery_started").count(), 1)
