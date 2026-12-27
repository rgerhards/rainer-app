"""Explicit full-feature fixture for integration tests that exercise optional modules."""
from accounts.models import Account
from core.modules import enabled_modules


def full_account(**kwargs):
    kwargs.setdefault("module_keys", [module.key for module in enabled_modules()])
    return Account.objects.create(**kwargs)
