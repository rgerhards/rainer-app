import uuid

from django.conf import settings
from django.db import models


def initial_modules():
    return ["tasks"]


class Account(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    handle = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    epoch = models.PositiveBigIntegerField(default=0)
    emergency = models.BooleanField(default=False)
    module_keys = models.JSONField(default=initial_modules, db_default=["tasks"])
    module_revision = models.PositiveIntegerField(default=0, db_default=0)
    manages_installation = models.BooleanField(default=False, db_default=False)
    allow_password_only = models.BooleanField(default=False, db_default=False)
    login_revision = models.PositiveIntegerField(default=0, db_default=0)
    totp = models.BinaryField(default=bytes)
    last_totp = models.BigIntegerField(default=-1)

    @property
    def password_only_allowed(self):
        return self.allow_password_only and not self.emergency

    @property
    def optional_totp_setup(self):
        return self.password_only_allowed and not self.manages_installation

    @property
    def required_keys(self):
        return 2 if self.emergency else 1


class Enrollment(models.Model):
    account = models.OneToOneField(Account, on_delete=models.CASCADE)
    secret_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    claimed_at = models.DateTimeField(null=True)
    password = models.CharField(max_length=128, blank=True)
    recovery_hashes = models.JSONField(default=list)
    recovery_receipt = models.CharField(max_length=64, blank=True)
    totp = models.BinaryField(default=bytes)
    last_totp = models.BigIntegerField(default=-1)


class SecurityKey(models.Model):
    account = models.ForeignKey(Account, on_delete=models.CASCADE)
    enrollment = models.ForeignKey(Enrollment, null=True, on_delete=models.CASCADE)
    credential_hash = models.CharField(max_length=64, unique=True)
    credential = models.BinaryField()
    counter = models.PositiveBigIntegerField(default=0)
    backup_eligible = models.BooleanField(default=False)
    label = models.CharField(max_length=80)
    tested_at = models.DateTimeField(null=True)
    revoked = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class RecoveryCode(models.Model):
    account = models.ForeignKey(Account, on_delete=models.CASCADE)
    code_hash = models.CharField(max_length=64, unique=True)
    used_at = models.DateTimeField(null=True)


class Challenge(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session_hash = models.CharField(max_length=64)
    purpose = models.CharField(max_length=20)
    details = models.JSONField()
    expires_at = models.DateTimeField(db_index=True)


class AttemptLimit(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    available_at = models.DateTimeField(db_index=True)
    count = models.PositiveSmallIntegerField(default=0)


class SecurityEvent(models.Model):
    actor = models.ForeignKey(
        Account, null=True, on_delete=models.SET_NULL, related_name="security_actions"
    )
    subject = models.ForeignKey(
        Account, null=True, on_delete=models.SET_NULL, related_name="security_events"
    )
    action = models.CharField(max_length=40)
    created_at = models.DateTimeField(auto_now_add=True)
