from hashlib import sha256
from io import BytesIO
from unittest import SkipTest

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from accounts.models import Account

if not apps.is_installed("tracks"):
    raise SkipTest("Tracks sind in diesem Lauf deaktiviert.")

from .gpx import analyze
from .models import Hike, HikePhoto, Track


def _upload_file():
    exif = Image.Exif()
    exif[274] = 6
    exif[305] = "private image metadata"
    original = BytesIO()
    Image.new("RGB", (2560, 1280), "green").save(original, format="JPEG", exif=exif)
    return SimpleUploadedFile("kraut.jpg", original.getvalue(), content_type="image/jpeg")


class HikePhotoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = Account.objects.create(user=users.create_user("photo-owner"))
        cls.other = Account.objects.create(user=users.create_user("photo-other"))
        raw = b'<gpx><trk><trkseg><trkpt lat="47" lon="11"/></trkseg></trk></gpx>'
        for source_id, name in [("101", "Pfad A"), ("102", "Pfad B")]:
            track = Track.objects.create(
                owner=cls.owner.user, source_id=source_id, original_gpx=raw,
                source_sha256=sha256(raw).hexdigest(), **analyze(raw),
            )
            hike = Hike.objects.create(owner=cls.owner.user, standard_track=track, name=name)
            if source_id == "101":
                cls.hike = hike
            else:
                cls.other_hike = hike

    def login(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def test_owner_uploads_and_receives_rotated_metadata_free_jpeg(self):
        self.login(self.owner)
        result = self.client.post(reverse("tracks:hike-photo-upload", args=[self.hike.pk]), {"photo": _upload_file()})
        hike_url = reverse("tracks:hike", args=[self.hike.pk])
        self.assertRedirects(result, f"{hike_url}#wanderfotos", fetch_redirect_response=False)
        photo = self.hike.photos.get()
        image_url = reverse("tracks:hike-photo", args=[self.hike.pk, photo.pk])
        self.assertContains(self.client.get(hike_url), image_url)
        response = self.client.get(image_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Content-Type"], "image/jpeg")
        self.assertIn("no-store", response.headers["Cache-Control"])
        with Image.open(BytesIO(response.content)) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertEqual(image.size, (1024, 2048))
            self.assertFalse(image.getexif())
            expected = BytesIO()
            Image.new("RGB", (1, 1)).save(expected, format="JPEG", quality=85)
            with Image.open(expected) as reference:
                self.assertEqual(image.quantization, reference.quantization)

    def test_invalid_upload_creates_no_photo(self):
        self.login(self.owner)
        forged_image = SimpleUploadedFile("fake.jpg", b"not an image", content_type="image/jpeg")
        url = reverse("tracks:hike-photo-upload", args=[self.hike.pk])
        response = self.client.post(url, {"photo": forged_image}, follow=True)
        self.assertContains(response, "Bitte wähle eine lesbare JPEG-, PNG- oder WebP-Datei.")
        self.assertFalse(self.hike.photos.exists())

    def test_photo_endpoints_require_owner_and_matching_hike(self):
        photo = self.hike.photos.create(image=b"example")
        upload_url = reverse("tracks:hike-photo-upload", args=[self.hike.pk])
        image_url = reverse("tracks:hike-photo", args=[self.hike.pk, photo.pk])
        delete_url = reverse("tracks:hike-photo-delete", args=[self.hike.pk, photo.pk])
        self.assertEqual(self.client.get(image_url).status_code, 302)
        self.login(self.other)
        self.assertEqual(self.client.post(upload_url, {"photo": _upload_file()}).status_code, 404)
        self.assertEqual(self.client.get(image_url).status_code, 404)
        self.assertEqual(self.client.post(delete_url).status_code, 404)
        self.login(self.owner)
        other_args = [self.other_hike.pk, photo.pk]
        self.assertEqual(self.client.get(reverse("tracks:hike-photo", args=other_args)).status_code, 404)
        self.assertEqual(self.client.post(reverse("tracks:hike-photo-delete", args=other_args)).status_code, 404)
        self.assertEqual(self.client.get(delete_url).status_code, 405)
        self.assertTrue(HikePhoto.objects.filter(pk=photo.pk).exists())
        self.assertEqual(self.client.post(delete_url).status_code, 302)
        self.assertFalse(HikePhoto.objects.filter(pk=photo.pk).exists())
