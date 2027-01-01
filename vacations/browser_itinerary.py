from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.urls import reverse
from playwright.sync_api import sync_playwright, expect

from accounts.models import Account
from .atlas_models import Destination, PlanningDraft
from .browser_atlas import TILE_IMAGE


class JourneyBrowser(StaticLiveServerTestCase):
    def test_journey(self):
        user = get_user_model().objects.create_user("planner")
        account = Account.objects.create(user=user, module_keys=["vacations"])
        draft = PlanningDraft.objects.create(space=Destination.objects.create(owner=user, title="Nordsee"))
        self.client.force_login(user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()
        url = self.live_server_url + reverse("vacations:itinerary", args=[draft.pk])
        errors = []

        simulate_road = False

        def intercept(route):
            host = urlsplit(route.request.url).hostname
            if host == "tile.openstreetmap.org":
                return route.fulfill(content_type="image/svg+xml", body=TILE_IMAGE)
            if host == urlsplit(self.live_server_url).hostname and "/route/" in route.request.url:
                return route.fulfill(json={"points": [[49, 9], [49.1, 9.2], [49.2, 9.3]],
                                           "meters": 21400, "seconds": 4020} if simulate_road else {})
            if host == urlsplit(self.live_server_url).hostname:
                return route.continue_()
            errors.append(host)
            route.abort()

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(service_workers="block")
            page.set_default_timeout(4000)
            page.route("**/*", intercept)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.context.add_cookies([dict(name=settings.SESSION_COOKIE_NAME, value=session.session_key,
                                           url=self.live_server_url)])
            page.goto(url)
            page.select_option("#id_flight", "True")
            page.fill("#id_arrival_flight_number", "XY123")
            page.fill("#id_start_date", "2030-07-01")
            page.fill("#id_end_date", "2030-07-04")
            page.get_by_text("Reisedaten speichern").click()
            expect(page.locator(".schedule")).to_contain_text("XY123")
            for n in (1, 2):
                page.locator("#journey-map").click(position={"x": 120 + 100*n, "y": 120})
                page.fill("#id_title", f"Etappe {n}")
                page.fill("#id_day", f"2030-07-0{n}")
                page.get_by_text("Station speichern").click()
                expect(page.locator(".pin")).to_have_count(n)
            expect(page.locator("#road-summary")).to_contain_text("Luftlinie")
            simulate_road = True
            page.reload()
            expect(page.locator("#road-summary")).to_contain_text("21,4 km · 1 Std. 7 Min.")
            expect(page.locator(".schedule")).to_contain_text("Ab Etappe 1")
            page.fill("#id_since", "2030-07-02")
            page.fill("#id_until", "2030-07-02")
            page.locator("#id_until").press("Enter")
            expect(page.locator(".pin")).to_have_count(1)
            page.locator(".locate").click()
            expect(page.locator(".leaflet-popup")).to_contain_text("Etappe 2")
            page.get_by_text("Gesamte Reise", exact=True).click()
            expect(page.locator(".pin")).to_have_count(2)
            page.locator("#profile summary").click()
            page.locator("#station summary").first.click()
            for width in (320, 390, 1440):
                page.set_viewport_size({"width": width, "height": 810})
                for theme in ("light", "dark"):
                    page.emulate_media(color_scheme=theme)
                    for size in ("100%", "200%"):
                        page.evaluate("s => document.documentElement.style.fontSize=s", size)
                        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"),
                                        (width, theme, size, page.evaluate("""[...document.querySelectorAll('*')]
                                            .filter(e=>e.offsetWidth && e.getBoundingClientRect().right>innerWidth)
                                            .map(e=>[e.tagName,e.className]).slice(-10)""")))
            self.assertEqual(errors, [])
            browser.close()
