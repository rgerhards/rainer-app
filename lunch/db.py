from django.db.models import Func, UUIDField


class EntryVersion(Func):
    """Create a revision even when an older application omits the column."""

    function = "GEN_RANDOM_UUID"
    output_field = UUIDField()
    arity = 0

    def as_sqlite(self, compiler, connection, **extra_context):
        return "lower(hex(randomblob(16)))", ()
