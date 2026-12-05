import hashlib
import hmac
import secrets
import struct
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from base64 import b32decode
from datetime import timedelta
from pathlib import Path

from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.contrib.auth import get_user_model
from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone
from fido2.cose import ES256
from fido2.utils import websafe_encode
from fido2.webauthn import (
    AttestationObject, AttestedCredentialData, AuthenticatorData, CollectedClientData,
)

from .models import Account, Enrollment, RecoveryCode, SecurityEvent, SecurityKey
from .services import console_bootstrap, digest, new_totp, totp_seed

HOST = "rainer.test"
ORIGIN = f"https://{HOST}"
PASSWORD = "eine zufaellige Kette 59382!"
AAGUID = uuid.UUID("49c1d57f-9f75-4af0-915b-1e85f1ed2b21")
UP_UV = AuthenticatorData.FLAG.UP | AuthenticatorData.FLAG.UV


def https_client(**kwargs):
    return Client(HTTP_HOST=HOST, HTTPS="on", **kwargs)


def otp(encrypted):
    key = b32decode(totp_seed(encrypted))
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


def make_certificate(name, key, *, issuer=None, issuer_key=None, ca=False):
    now = timezone.now()
    common_name = x509.NameAttribute(x509.NameOID.COMMON_NAME, name)
    subject = x509.Name([common_name] if ca else [
        x509.NameAttribute(x509.NameOID.COUNTRY_NAME, "DE"),
        x509.NameAttribute(x509.NameOID.ORGANIZATION_NAME, "Test fixture"),
        x509.NameAttribute(x509.NameOID.ORGANIZATIONAL_UNIT_NAME, "Authenticator Attestation"),
        common_name,
    ])
    return (
        x509.CertificateBuilder().subject_name(subject).issuer_name(issuer or subject)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        .sign(issuer_key or key, hashes.SHA256())
    )


class VirtualAuthenticator:
    """Software fixture for server-side attestation and assertion validation."""

    def __init__(self):
        root_key = ec.generate_private_key(ec.SECP256R1())
        self.root = make_certificate("test FIDO root", root_key, ca=True)
        self.attest_key = ec.generate_private_key(ec.SECP256R1())
        self.leaf = make_certificate(
            "test FIDO leaf", self.attest_key, issuer=self.root.subject, issuer_key=root_key,
        )
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.raw_id = secrets.token_bytes(32)
        self.rp_hash = hashlib.sha256(HOST.encode()).digest()

    def result(self, options, response):
        credential_id = websafe_encode(self.raw_id)
        return {"challenge_id": options["challenge_id"], "credential": {
            "id": credential_id, "rawId": credential_id, "type": "public-key", "response": response,
        }}

    def registration(self, options, *, origin=ORIGIN, fmt="packed", flags=UP_UV):
        client_data = CollectedClientData.create(
            CollectedClientData.TYPE.CREATE, options["publicKey"]["challenge"], origin
        )
        credential = AttestedCredentialData.create(AAGUID.bytes, self.raw_id,
                                                   ES256.from_cryptography_key(self.key.public_key()))
        data = AuthenticatorData.create(self.rp_hash, flags | AuthenticatorData.FLAG.AT, 0, credential)
        signature = self.attest_key.sign(data + client_data.hash, ec.ECDSA(hashes.SHA256()))
        attestation = AttestationObject.create(fmt, data, {
            "alg": -7, "sig": signature, "x5c": [self.leaf.public_bytes(serialization.Encoding.DER)],
        })
        return self.result(options, {"attestationObject": websafe_encode(attestation),
                                     "clientDataJSON": client_data.b64})

    def assertion(self, options, *, counter, flags=UP_UV, rp_hash=None, user_handle=None):
        client_data = CollectedClientData.create(
            CollectedClientData.TYPE.GET, options["publicKey"]["challenge"], ORIGIN
        )
        data = AuthenticatorData.create(rp_hash or self.rp_hash, flags, counter)
        signature = self.key.sign(data + client_data.hash, ec.ECDSA(hashes.SHA256()))
        return self.result(options, {
            "clientDataJSON": client_data.b64, "authenticatorData": websafe_encode(data),
            "signature": websafe_encode(signature), "userHandle": user_handle,
        })


@override_settings(
    ALLOWED_HOSTS=[HOST], AUTH_FERNET_KEYS=[Fernet.generate_key().decode("ascii")],
    WEBAUTHN_ORIGIN=ORIGIN, WEBAUTHN_RP_ID=HOST, WEBAUTHN_YUBIKEY_AAGUIDS=[str(AAGUID)],
)
class WebAuthnTests(TestCase):
    def setUp(self):
        self.client = https_client()
        self.device = VirtualAuthenticator()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root_path = Path(temporary.name) / "root.pem"
        root_path.write_bytes(self.device.root.public_bytes(serialization.Encoding.PEM))
        trusted = override_settings(WEBAUTHN_YUBIKEY_ROOTS=[root_path])
        trusted.enable()
        self.addCleanup(trusted.disable)
        secret = console_bootstrap("rainer")
        self.assertRedirects(self.client.post(reverse("accounts:login"), {
            "username": "rainer", "password": secret,
        }, secure=True), reverse("accounts:setup"), fetch_redirect_response=False)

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

    def test_packed_signature_and_model_enforced(self):
        options = self.begin("register", {"label": "Schlüssel"})
        payload = self.device.registration(options, origin="https://other.example")
        self.assertEqual(self.complete("register", payload).status_code, 400)
        self.assertEqual(SecurityKey.objects.count(), 0)
        self.assertEqual(self.complete("register", self.device.registration(options)).status_code, 400)

        options = self.begin("register", {"label": "Schlüssel"})
        with override_settings(WEBAUTHN_YUBIKEY_AAGUIDS=[]):
            self.assertEqual(self.complete("register", self.device.registration(options)).status_code, 400)
        options = self.begin("register", {"label": "Schlüssel"})
        with override_settings(WEBAUTHN_YUBIKEY_ROOTS=[]):
            self.assertEqual(self.complete("register", self.device.registration(options)).status_code, 400)

        options = self.begin("register", {"label": "Schlüssel"})
        untrusted = VirtualAuthenticator()
        self.assertEqual(self.complete("register", untrusted.registration(options)).status_code, 400)
        options = self.begin("register", {"label": "Schlüssel"})
        self.assertEqual(self.complete("register", self.device.registration(options, fmt="none")).status_code,
                         400)
        self.assertEqual(SecurityKey.objects.count(), 0)

    def test_complete_enrollment_then_hardware_only_login(self):
        setup_url = reverse("accounts:setup")
        self.client.post(setup_url, {
            "action": "password", "password": PASSWORD, "confirmation": PASSWORD,
        }, secure=True)
        self.client.post(setup_url, {"action": "totp_start"}, secure=True)
        enrollment = Enrollment.objects.get()
        self.client.post(setup_url, {
            "action": "totp_verify", "totp": otp(enrollment.totp),
        }, secure=True)

        options = self.begin("register", {"label": "Schlüssel"})
        response = self.complete("register", self.device.registration(options))
        self.assertEqual(response.status_code, 200, response.content)
        key = SecurityKey.objects.get()
        self.assertIsNone(key.tested_at)
        self.client.post(setup_url, {"action": "issue_codes"}, secure=True)
        self.assertFalse(Account.objects.get().user.is_active)

        options = self.begin("test", {"key": key.pk})
        self.assertEqual(self.complete("test", self.device.assertion(
            options, counter=1, flags=AuthenticatorData.FLAG.UP,
        )).status_code, 400)
        options = self.begin("test", {"key": key.pk})
        response = self.complete("test", self.device.assertion(options, counter=1))
        self.assertEqual(response.status_code, 200, response.content)

        response = self.client.post(setup_url, {"action": "issue_codes"}, secure=True)
        self.assertContains(response, "Wiederherstellungscodes")
        codes = response.context["codes"]
        self.assertFalse(Account.objects.get().user.is_active)
        self.assertFalse(RecoveryCode.objects.exists())
        wrong = self.client.post(setup_url, {"action": "activate", "confirmation": "invalid"}, secure=True)
        self.assertEqual(wrong.status_code, 200)
        self.assertFalse(Account.objects.get().user.is_active)
        activate = self.client.post(setup_url, {
            "action": "activate", "confirmation": response.context["confirmation"],
        }, secure=True)
        self.assertRedirects(activate, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertEqual(set(RecoveryCode.objects.values_list("code_hash", flat=True)),
                         {digest(code) for code in codes})
        self.assertTrue(Account.objects.get().user.is_active)
        self.assertTrue(Account.objects.get().user.password.startswith("argon2$"))

        handle = websafe_encode(Account.objects.get().handle.bytes)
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
