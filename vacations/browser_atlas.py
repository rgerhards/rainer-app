from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.conf import settings
from accounts.models import Account
from playwright.sync_api import sync_playwright
from vacations.models import Vacation, VacationSource


class Browser(StaticLiveServerTestCase):
    def test_mobile(self):
        u = get_user_model().objects.create_user("test")
        account = Account.objects.create(user=u, module_keys=["vacations"])
        t = Vacation.objects.create(
            source=VacationSource.objects.create(owner=u, checksum="a"),
            first_line=1,
            last_line=1,
            destination="Sonntagsausflug",
        )
        self.client.force_login(u)
        s = self.client.session
        s["account_epoch"] = account.epoch
        s.save()
        with sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page(viewport={"width": 360, "height": 810})
            page.set_default_timeout(4000)
            page.context.add_cookies(
                [dict(name=settings.SESSION_COOKIE_NAME, value=s.session_key, url=self.live_server_url)]
            )
            page.goto(self.live_server_url + reverse("vacations:atlas"))
            page.get_by_text("Beide Reiseziele hinzufügen").click()
            page.get_by_text("Großrinderfeld & Taubertal", exact=True).click()
            page.wait_for_selector(".leaflet-container")
            self.assertTrue(page.locator("canvas").first.is_visible())
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            page.get_by_text("Eintrag anlegen").click()
            page.locator("#id_title").fill("Testwanderung")
            page.get_by_role("button", name="Speichern").click()
            article = page.locator("article").filter(has_text="Testwanderung")
            article.locator("summary").click()
            article.locator("select").select_option(str(t.pk))
            article.get_by_text("Im Reiseplan freigeben").click()
            page.set_viewport_size({"width": 1280, "height": 900})
            page.goto(self.live_server_url + reverse("vacations:atlas_plan", args=[t.pk]))
            page.get_by_text("Testwanderung").wait_for()
            page.locator("input[type=date]").fill("2027-01-03")
            page.get_by_text("Einplanen").click()
            page.locator("input[type=date]").wait_for()
            self.assertEqual(page.locator("input[type=date]").input_value(), "2027-01-03")
            b.close()
