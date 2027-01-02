import re
from hashlib import sha256
from uuid import uuid4

from django.conf import settings
from django.db import models

from .db import EntryVersion


_BULLET = re.compile(r"^[-*•–]\s+")
_STEP_NUMBER = re.compile(r"^\d{1,3}[.)]\s+")


def normalize_line_endings(value):
    return value.replace("\r\n", "\n").replace("\r", "\n")


class DishTag(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField(max_length=40)
    name_key = models.CharField(max_length=40, editable=False)

    class Meta:
        ordering = ["name_key", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "name_key"], name="lunch_dish_tag_owner_name"),
        ]

    @staticmethod
    def normalize_name(name):
        return " ".join(name.split())

    @classmethod
    def key_for_name(cls, name):
        return cls.normalize_name(name).casefold()

    def save(self, *args, **kwargs):
        self.name = self.normalize_name(self.name)
        self.name_key = self.key_for_name(self.name)
        return super().save(*args, **kwargs)


class Dish(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.TextField(max_length=2000)
    name_key = models.CharField(max_length=64, editable=False)
    servings = models.PositiveSmallIntegerField(null=True, blank=True)
    total_minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    source = models.CharField(max_length=500, blank=True, default="", db_default="")
    ingredients = models.TextField(max_length=10000, blank=True, default="", db_default="")
    steps = models.TextField(max_length=20000, blank=True, default="", db_default="")
    recipe = models.TextField(blank=True)
    tags = models.ManyToManyField(DishTag, blank=True, related_name="dishes")
    favorite = models.BooleanField(default=False, db_default=False)
    photo = models.BinaryField(null=True, blank=True)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "name_key"], name="lunch_dish_owner_name"),
        ]

    @staticmethod
    def normalize_name(name):
        return normalize_line_endings(name).strip().casefold()

    @classmethod
    def key_for_name(cls, name):
        # A long UTF-8 name may exceed PostgreSQL's index entry size limit.
        return sha256(cls.normalize_name(name).encode("utf-8")).hexdigest()

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        if update_fields is None or "name" in update_fields:
            self.name = normalize_line_endings(self.name).strip()
            self.name_key = self.key_for_name(self.name)
            if update_fields is not None:
                kwargs["update_fields"] = {*update_fields, "name_key"}
        return super().save(*args, **kwargs)

    @property
    def ingredient_lines(self):
        return [_BULLET.sub("", line) for line in _lines(self.ingredients)]

    @property
    def step_lines(self):
        return [_STEP_NUMBER.sub("", line) for line in _lines(self.steps)]

    @property
    def source_url(self):
        source = self.source.strip()
        if source.startswith(("https://", "http://")) and not any(c.isspace() for c in source):
            return source
        return ""

    @property
    def has_recipe(self):
        return bool(self.ingredients.strip() or self.steps.strip() or self.recipe.strip())


def _lines(value):
    return [line.strip() for line in normalize_line_endings(value).split("\n") if line.strip()]


class RecipeImport(models.Model):
    """A recipe read from a file, text or web page, waiting to be checked before it becomes a Dish."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    batch = models.UUIDField(db_index=True)
    position = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    data = models.JSONField()
    photo = models.BinaryField(null=True, blank=True)

    class Meta:
        ordering = ["batch", "position"]


class LunchEntry(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    date = models.DateField()
    meal = models.TextField(max_length=2000)
    comment = models.TextField(max_length=2000, blank=True)
    dish = models.ForeignKey(Dish, on_delete=models.SET_NULL, null=True, blank=True)
    photo = models.BinaryField(null=True, blank=True)
    version = models.UUIDField(default=uuid4, db_default=EntryVersion(), editable=False)

    class Meta:
        ordering = ["-date"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "date"], name="lunch_entry_owner_date"),
        ]


class MobileDevice(models.Model):
    account = models.ForeignKey("accounts.Account", on_delete=models.CASCADE)
    account_epoch = models.PositiveBigIntegerField()
    code_digest = models.CharField(max_length=64, unique=True, null=True)
    expires_at = models.DateTimeField()
    token_digest = models.CharField(max_length=64, unique=True, null=True)
    paired_at = models.DateTimeField(null=True)


class MobileWrite(models.Model):
    device = models.ForeignKey(MobileDevice, on_delete=models.CASCADE)
    request_id = models.UUIDField()
    digest = models.CharField(max_length=64)
    version = models.UUIDField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["device", "request_id"], name="lunch_mobile_write_device_request"),
        ]


class ChargingPreferences(models.Model):
    account = models.OneToOneField("accounts.Account", on_delete=models.CASCADE)
    networks = models.JSONField(default=list)
    cards = models.JSONField(default=list)


class WifiPlaceSet(models.Model):
    account = models.OneToOneField("accounts.Account", primary_key=True, on_delete=models.CASCADE)
    revision = models.PositiveBigIntegerField(default=0)
    places = models.JSONField(default=list)


class VehicleSet(models.Model):
    account = models.OneToOneField("accounts.Account", primary_key=True, on_delete=models.CASCADE)
    revision = models.PositiveBigIntegerField(default=0)
    vehicles = models.JSONField(default=list)


class MobileTripReceipt(models.Model):
    trip_id = models.PositiveBigIntegerField()
    account = models.ForeignKey("accounts.Account", on_delete=models.CASCADE)
    request_id = models.UUIDField()
    digest = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["account", "request_id"], name="lunch_unique_mobile_trip_request"),
        ]


class DeparturePreferences(models.Model):
    MIN_DURATION_MINUTES = 1
    MAX_DURATION_MINUTES = 15
    INTERVAL_CHOICES = (
        (30, "30 Sekunden"),
        (45, "45 Sekunden"),
        (60, "60 Sekunden"),
        (90, "90 Sekunden"),
        (120, "120 Sekunden"),
    )

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    enabled = models.BooleanField(default=True)
    duration_minutes = models.PositiveSmallIntegerField(default=5)
    interval_seconds = models.PositiveSmallIntegerField(choices=INTERVAL_CHOICES, default=60)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(duration_minutes__gte=1, duration_minutes__lte=15),
                name="lunch_departure_duration_range",
            ),
            models.CheckConstraint(
                condition=models.Q(interval_seconds__in=(30, 45, 60, 90, 120)),
                name="lunch_departure_interval_valid",
            ),
        ]


class LocationDiaryPoint(models.Model):
    account = models.ForeignKey("accounts.Account", on_delete=models.CASCADE)
    app_version = models.CharField(max_length=11, blank=True, null=True)
    point_id = models.UUIDField()
    session_id = models.UUIDField(null=True, blank=True)
    missed = models.BooleanField(default=False)
    recorded_at = models.DateTimeField()
    latitude = models.FloatField()
    longitude = models.FloatField()
    accuracy = models.FloatField()
    altitude_wgs84_m = models.FloatField(null=True, blank=True)
    vertical_accuracy_m = models.FloatField(null=True, blank=True)
    altitude_msl_m = models.FloatField(null=True, blank=True)
    msl_accuracy_m = models.FloatField(null=True, blank=True)
    msl_calculated = models.BooleanField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["account", "point_id"], name="lunch_diary_account_point"),
        ]
        indexes = [
            models.Index(fields=["account", "recorded_at"], name="lunch_diary_account_time"),
        ]


class LocationMeasurement(models.Model):
    class Mode(models.TextChoices):
        PERIODIC = "periodic"
        LIVE = "live"

    class Result(models.TextChoices):
        FIX = "fix"
        FIRST_FIX = "first_fix"
        TIMEOUT = "timeout"
        UNAVAILABLE = "unavailable"
        CANCELLED = "cancelled"

    class IdleMode(models.TextChoices):
        ACTIVE = "active"
        LIGHT = "light"
        DEEP = "deep"
        UNKNOWN = "unknown"

    class Trigger(models.TextChoices):
        INITIAL = "initial"
        INTERVAL = "interval"
        WIFI_EXIT = "wifi_exit"
        MOTION = "motion"
        RESUME = "resume"
        ACTIVITY = "activity"
        CAR_START = "car_start"
        CAR_END = "car_end"
        BT_START = "bt_start"
        BT_END = "bt_end"
        DEEP_DRIVE = "deep_drive"

    account = models.ForeignKey("accounts.Account", on_delete=models.CASCADE)
    app_version = models.CharField(max_length=11, blank=True, null=True)
    measurement_id = models.UUIDField()
    session_id = models.UUIDField()
    recorded_at = models.DateTimeField()
    duration_ms = models.PositiveBigIntegerField()
    battery = models.PositiveSmallIntegerField(null=True, blank=True)
    plugged = models.BooleanField(null=True, blank=True)
    mode = models.CharField(max_length=8, choices=Mode.choices)
    result = models.CharField(max_length=11, choices=Result.choices)
    point_id = models.UUIDField(null=True, blank=True)
    accuracy = models.FloatField(null=True, blank=True)
    interval_s = models.IntegerField()
    target_m = models.IntegerField()
    planned_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    idle_mode = models.CharField(max_length=7, choices=IdleMode.choices, null=True, blank=True)
    end_idle_mode = models.CharField(max_length=7, choices=IdleMode.choices, null=True, blank=True)
    trigger = models.CharField(max_length=10, choices=Trigger.choices, null=True, blank=True)
    missed_intervals = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["account", "measurement_id"], name="lunch_measurement_account_id"),
        ]
        indexes = [
            models.Index(fields=["account", "recorded_at"], name="lunch_measurement_account_time"),
        ]


class LocationRest(models.Model):
    class Sensor(models.TextChoices):
        STATIONARY_MOTION = "stationary_motion"
        WIFI = "wifi"
        DOZE = "doze"
        LIGHT_DOZE = "light_doze"
        DEEP_DOZE = "deep_doze"

    class Reason(models.TextChoices):
        MOTION = "motion"
        STOP = "stop"
        DISABLED = "disabled"
        INTERRUPTED = "interrupted"
        DISCONNECTED = "disconnected"
        CHANGED = "changed"
        AWAKE = "awake"
        TRANSITION = "transition"

    account = models.ForeignKey("accounts.Account", on_delete=models.CASCADE)
    app_version = models.CharField(max_length=11, blank=True, null=True)
    rest_id = models.UUIDField()
    session_id = models.UUIDField()
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField()
    before_id = models.UUIDField(null=True, blank=True)
    after_id = models.UUIDField(null=True, blank=True)
    battery_start = models.PositiveSmallIntegerField(null=True, blank=True)
    battery_end = models.PositiveSmallIntegerField(null=True, blank=True)
    plugged_start = models.BooleanField(null=True, blank=True)
    plugged_end = models.BooleanField(null=True, blank=True)
    sensor = models.CharField(max_length=17, choices=Sensor.choices)
    reason = models.CharField(max_length=12, choices=Reason.choices)
    place = models.CharField(max_length=80, blank=True, default="")
    poi_id = models.UUIDField(null=True, blank=True)
    poi_lat = models.FloatField(null=True, blank=True)
    poi_lon = models.FloatField(null=True, blank=True)
    poi_radius = models.PositiveSmallIntegerField(null=True, blank=True)
    poi_area = models.CharField(max_length=60, blank=True, default="", db_default="")
    interval_s = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["account", "rest_id"], name="lunch_rest_account_id"),
            models.CheckConstraint(
                condition=models.Q(ended_at__gte=models.F("started_at")), name="lunch_rest_end_after_start",
            ),
        ]
        indexes = [
            models.Index(fields=["account", "started_at"], name="lunch_rest_account_start"),
            models.Index(fields=["account", "ended_at"], name="lunch_rest_account_end"),
        ]


class PowerEvent(models.Model):
    class Kind(models.TextChoices):
        START = "start"
        STOP = "stop"
        SCREEN_ON = "screen_on"
        SCREEN_OFF = "screen_off"
        USER_PRESENT = "user_present"
        LIGHT_CHANGED = "light_changed"
        DEEP_CHANGED = "deep_changed"
        SAVER_CHANGED = "saver_changed"
        POWER_CONNECTED = "power_connected"
        POWER_DISCONNECTED = "power_disconnected"
        MOTION = "motion"
        TEST_ON = "test_on"
        TEST_OFF = "test_off"
        SAMPLE_START = "sample_start"
        SAMPLE_END = "sample_end"
        DRIVE_REQUEST = "drive_request"
        DRIVE_RELEASE = "drive_release"
        VEHICLE_ENTER = "vehicle_enter"
        VEHICLE_EXIT = "vehicle_exit"
        WALK_ENTER = "walk_enter"
        WALK_EXIT = "walk_exit"
        RUN_ENTER = "run_enter"
        RUN_EXIT = "run_exit"
        BIKE_ENTER = "bike_enter"
        BIKE_EXIT = "bike_exit"
        STILL_ENTER = "still_enter"
        STILL_EXIT = "still_exit"
        ACTIVITY_WIFI = "activity_wifi"
        ACTIVITY_BUSY = "activity_busy"
        ACTIVITY_RECENT = "activity_recent"
        ACTIVITY_DEEP = "activity_deep"
        ACTIVITY_STALE = "activity_stale"
        ACTIVITY_OFF = "activity_off"
        ACTIVITY_BLOCKED = "activity_blocked"
        SERVICE_RECOVERED = "service_recovered"
        ACTIVITY_SAMPLE = "activity_sample"
        WIFI_GRACE = "wifi_grace"
        WIFI_REJOINED = "wifi_rejoined"
        WIFI_EXPIRED = "wifi_expired"
        WIFI_SWITCH = "wifi_switch"
        WIFI_VEHICLE = "wifi_vehicle"
        WIFI_CONNECTED = "wifi_connected"
        WIFI_LOST = "wifi_lost"
        WIFI_SNAPSHOT = "wifi_snapshot"
        WIFI_IDENTIFIED = "wifi_identified"
        BT_CONNECTED = "bt_connected"
        BT_DISCONNECTED = "bt_disconnected"

    class BluetoothType(models.TextChoices):
        CAR_AUDIO = "car_audio", "Auto-Audio"
        HEADSET = "headset", "Headset"
        WEARABLE = "wearable", "Wearable"
        OTHER = "other", "Sonstiges Gerät"
        UNKNOWN = "unknown", "Unbekannt"

    WIFI_IDENTITY_KINDS = frozenset({
        Kind.WIFI_CONNECTED, Kind.WIFI_LOST, Kind.WIFI_SNAPSHOT, Kind.WIFI_IDENTIFIED,
    })
    BLUETOOTH_KINDS = frozenset({Kind.BT_CONNECTED, Kind.BT_DISCONNECTED})
    ACTIVITY_KINDS = frozenset({
        Kind.VEHICLE_ENTER, Kind.VEHICLE_EXIT, Kind.WALK_ENTER, Kind.WALK_EXIT,
        Kind.RUN_ENTER, Kind.RUN_EXIT, Kind.BIKE_ENTER, Kind.BIKE_EXIT, Kind.STILL_ENTER, Kind.STILL_EXIT,
    })

    account = models.ForeignKey("accounts.Account", on_delete=models.CASCADE)
    app_version = models.CharField(max_length=11, blank=True, null=True)
    event_id = models.UUIDField()
    session_id = models.UUIDField()
    recorded_at = models.DateTimeField()
    kind = models.CharField(max_length=18, choices=Kind.choices)
    elapsed_ms = models.PositiveBigIntegerField()
    activity_elapsed_ms = models.PositiveBigIntegerField(null=True, blank=True)
    confidences = models.JSONField(null=True, blank=True)
    light_idle = models.BooleanField(null=True, blank=True)
    deep_idle = models.BooleanField()
    interactive = models.BooleanField()
    locked = models.BooleanField()
    power_save = models.BooleanField()
    battery = models.PositiveSmallIntegerField(null=True, blank=True)
    plugged = models.BooleanField(null=True, blank=True)
    home_test = models.BooleanField()
    wifi_tag = models.CharField(max_length=16, null=True, blank=True)
    wifi_known = models.BooleanField(null=True, blank=True)
    bt_tag = models.CharField(max_length=16, null=True, blank=True)
    bt_type = models.CharField(max_length=9, choices=BluetoothType.choices, null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["account", "event_id"], name="lunch_power_event_account_id"),
        ]
        indexes = [
            models.Index(fields=["account", "recorded_at"], name="lunch_power_event_account_time"),
        ]


class WifiMidnightPoint(models.Model):
    """Confirmed place at local midnight, separate from GPS measurements."""
    stay = models.ForeignKey(LocationRest, on_delete=models.CASCADE)
    recorded_at = models.DateTimeField()
    confirmed_at = models.DateTimeField()
    latitude = models.FloatField()
    longitude = models.FloatField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["stay", "recorded_at"], name="lunch_wifi_midnight"),
        ]
