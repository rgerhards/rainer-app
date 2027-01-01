from urllib.parse import urlsplit

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.conf import settings
from accounts.models import Account
from playwright.sync_api import expect, sync_playwright
from vacations.models import Vacation, VacationSource


TILE_HOSTS = {"tile.openstreetmap.org", "tiles.maps.eox.at"}
TILE_IMAGE = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256">'
    '<rect width="256" height="256" fill="#b2bead"/></svg>'
)


class Browser(StaticLiveServerTestCase):
    def assert_fits(self, page):
        page.wait_for_load_state("load")
        page.evaluate("document.fonts.ready")
        self.assertTrue(
            page.evaluate("document.documentElement.scrollWidth <= innerWidth"),
            page.evaluate("""() => [...document.querySelectorAll('body *')].filter(el =>
              el.getBoundingClientRect().right > innerWidth && el.offsetWidth
            ).map(el => [el.tagName, el.parentElement.className, el.innerText.slice(0,20), el.getBoundingClientRect().right]).slice(-12)"""),
        )

    def check_map_background(self, page, tile_requests):
        panel = page.locator("[data-atlas-map-panel]")
        controls = panel.get_by_role("group", name="Kartenhintergrund")
        streets = controls.get_by_role("checkbox", name="Karte", exact=True)
        aerial = controls.get_by_role("checkbox", name="Luftbild", exact=True)
        opacity = controls.get_by_role("slider", name="Deckkraft Luftbild")
        map_tiles = panel.locator('img.leaflet-tile-loaded[src^="https://tile.openstreetmap.org/"]')
        aerial_tile_selector = 'img.leaflet-tile-loaded[src^="https://tiles.maps.eox.at/"]'
        aerial_tiles = panel.locator(aerial_tile_selector)
        aerial_layer = panel.locator(".leaflet-tile-pane .leaflet-layer").filter(
            has=page.locator(aerial_tile_selector)
        )
        map_credit = panel.get_by_role("link", name="OpenStreetMap", exact=True)
        aerial_credit = panel.get_by_role("link", name="EOxCloudless", exact=True)

        expect(streets).to_be_checked()
        expect(aerial).not_to_be_checked()
        expect(opacity).to_be_hidden()
        expect(map_tiles.first).to_be_visible()
        expect(map_credit).to_be_visible()
        self.assertEqual(set(tile_requests), {"tile.openstreetmap.org"})

        streets.focus()
        page.keyboard.press("Tab")
        expect(aerial).to_be_focused()
        page.keyboard.press("Space")
        expect(aerial).to_be_checked()
        expect(aerial_tiles.first).to_be_visible()
        expect(aerial_credit).to_be_visible()
        expect(map_tiles.first).to_be_visible()
        self.assertEqual(set(tile_requests), TILE_HOSTS)
        expect(opacity).to_have_value("70")
        expect(aerial_layer).to_have_css("opacity", "0.7")
        page.keyboard.press("Tab")
        expect(opacity).to_be_focused()
        page.keyboard.press("ArrowRight")
        expect(opacity).to_have_value("75")
        expect(controls.locator("output")).to_have_text("75 %")
        expect(aerial_layer).to_have_css("opacity", "0.75")

        for width in (320, 390, 1440):
            for scheme in ("light", "dark"):
                for font_size in ("100%", "200%"):
                    with self.subTest(width=width, scheme=scheme, font_size=font_size):
                        page.set_viewport_size({"width": width, "height": 900})
                        page.emulate_media(color_scheme=scheme)
                        page.evaluate("size => document.documentElement.style.fontSize = size", font_size)
                        expect(streets).to_be_visible()
                        expect(aerial).to_be_visible()
                        expect(opacity).to_be_visible()
                        self.assertTrue(controls.evaluate("el => el.scrollWidth <= el.clientWidth"))
                        self.assert_fits(page)

        page.evaluate("document.documentElement.style.removeProperty('font-size')")
        page.emulate_media(color_scheme="light")
        page.set_viewport_size({"width": 360, "height": 810})
        streets.uncheck()
        expect(map_tiles).to_have_count(0)
        expect(map_credit).to_be_hidden()
        expect(opacity).to_be_hidden()
        expect(aerial).to_be_checked()
        expect(aerial_layer).to_have_css("opacity", "1")
        expect(aerial_credit).to_be_visible()

        aerial.press("Space")
        expect(aerial).not_to_be_checked()
        expect(aerial_tiles).to_have_count(0)
        expect(aerial_credit).to_be_hidden()
        expect(panel.locator(".atlas-map-pin").first).to_be_visible()
        request_count = len(tile_requests)
        panel.get_by_role("button", name="Vergrößern").press("Enter")
        expect(panel.locator(".leaflet-tile")).to_have_count(0)
        self.assertEqual(len(tile_requests), request_count)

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
            context = b.new_context(
                viewport={"width": 360, "height": 810},
                color_scheme="light",
                service_workers="block",
            )
            tile_requests = []
            unexpected_requests = []
            console_errors = []
            page_errors = []
            local_origin = urlsplit(self.live_server_url).netloc

            def serve_test_requests(route):
                url = urlsplit(route.request.url)
                if url.netloc == local_origin:
                    route.continue_()
                elif url.hostname in TILE_HOSTS and route.request.resource_type == "image":
                    tile_requests.append(url.hostname)
                    route.fulfill(content_type="image/svg+xml", body=TILE_IMAGE)
                else:
                    unexpected_requests.append(route.request.url)
                    route.abort()

            context.route("**/*", serve_test_requests)
            page = context.new_page()
            page.on("pageerror", lambda error: page_errors.append(str(error)))

            def record_console_error(message):
                if message.type == "error":
                    console_errors.append(message.text)

            page.on("console", record_console_error)
            page.set_default_timeout(4000)
            page.context.add_cookies(
                [dict(name=settings.SESSION_COOKIE_NAME, value=s.session_key, url=self.live_server_url)]
            )
            page.goto(self.live_server_url + reverse("vacations:atlas"))
            page.get_by_text("Beide Reiseziele hinzufügen").click()
            page.get_by_role("link", name="Großrinderfeld & Taubertal", exact=True).click()
            page.wait_for_selector(".leaflet-container")
            self.assertTrue(page.locator("canvas").first.is_visible())
            self.assert_fits(page)
            self.check_map_background(page, tile_requests)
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

            page.set_viewport_size({"width": 320, "height": 900})
            quick_form = page.locator("form.atlas-quick")
            save_link = quick_form.get_by_role("button", name="Link speichern", exact=True)
            url_field = quick_form.locator('input[name="source"]')
            tour_url = "https://www.komoot.com/tour/1234"
            url_field.fill(tour_url)
            self.assert_fits(page)
            save_link.click()
            tour = page.locator("article").filter(has_text="komoot.com")
            expect(tour.get_by_text("Wanderungen und Ausflüge")).to_be_visible()
            expect(tour.locator(f'a[href="{tour_url}"]')).to_be_visible()

            page.goto(self.live_server_url + reverse("vacations:overview"))
            lodging_url = "https://example.org/hotel-seeblick"
            url_field.fill(lodging_url)
            quick_form.locator("details summary").click()
            quick_form.locator('select[name="kind"]').select_option("lodging")
            self.assert_fits(page)
            save_link.click()
            page.goto(self.live_server_url + reverse("vacations:atlas"))
            page.get_by_role("link", name="Merkliste", exact=True).click()
            lodging_link = page.locator(f'a[href="{lodging_url}"]')
            lodging = page.locator("article").filter(has=lodging_link)
            expect(lodging.get_by_text("Unterkunft", exact=True)).to_be_visible()
            expect(lodging_link).to_be_visible()
            self.assert_fits(page)

            page.goto(self.live_server_url + reverse("vacations:atlas"))
            page.get_by_role("link", name="Reiseidee anlegen").click()
            page.locator("#id_title").fill("Roadtrip Iberien")
            page.get_by_role("button", name="Speichern").click()
            expect(page.get_by_role("heading", name="Roadtrip Iberien")).to_be_visible()
            expect(page.get_by_role("heading", name="Zeitstrahl", exact=True)).to_be_visible()
            page.get_by_role("link", name="Zum Atlas", exact=True).click()
            page.locator("#topics summary").click()
            for name in ("Klima und Reisezeit", "Flug und Mietwagen"):
                page.get_by_role("button", name=name + " im Fokus").click()
            expect(page.locator("#topics button[aria-pressed=true]")).to_have_count(2)
            self.assert_fits(page)
            url_field.fill("https://example.org/sevilla")
            save_link.click()
            page.get_by_text("Idee bearbeiten und freigeben").click()
            page.get_by_role("button", name="Als Reiseführer anzeigen").click()
            expect(page.locator("article").filter(has_text="sevilla")).to_be_visible()
            self.assert_fits(page)
            self.assertEqual(unexpected_requests, [])
            self.assertEqual(console_errors, [])
            self.assertEqual(page_errors, [])
            b.close()
