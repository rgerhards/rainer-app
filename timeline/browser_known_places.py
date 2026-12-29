"""Run explicitly with manage.py test timeline.browser_known_places and Playwright Chromium."""

from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.urls import reverse
from playwright.sync_api import expect, sync_playwright

from accounts.models import Account


TILE_HOST = "tile.openstreetmap.org"
TILE_IMAGE = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256">'
    '<rect width="256" height="256" fill="#b2bead"/></svg>'
)


class Browser(StaticLiveServerTestCase):
    def assert_layout(self, page, section, *controls):
        for width in (320, 390, 1440):
            for scheme in ("light", "dark"):
                for font_size in ("100%", "200%"):
                    with self.subTest(page=page.url, width=width, scheme=scheme, font_size=font_size):
                        page.set_viewport_size({"width": width, "height": 900})
                        page.emulate_media(color_scheme=scheme)
                        page.evaluate("size => document.documentElement.style.fontSize = size", font_size)
                        page.evaluate("document.fonts.ready")
                        for control in controls:
                            expect(control).to_be_visible()
                        self.assertTrue(section.evaluate("el => el.scrollWidth <= el.clientWidth"))
                        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        page.set_viewport_size({"width": 390, "height": 900})
        page.emulate_media(color_scheme="light")
        page.evaluate("document.documentElement.style.removeProperty('font-size')")

    def save(self, page, name):
        form_url = page.url
        with page.expect_response(
            lambda response: response.url == form_url and response.request.method == "POST"
        ) as saved:
            page.get_by_role("button", name=name, exact=True).press("Enter")
        self.assertEqual(saved.value.status, 302)
        expect(page).to_have_url(self.live_server_url + reverse("timeline:wifi_places"))
        page.wait_for_load_state("networkidle")

    def edit_location(self, page, place, tile_requests):
        place.get_by_role("link", name="Standort bearbeiten", exact=True).press("Enter")
        page.wait_for_load_state("networkidle")
        latitude = page.get_by_label("Breitengrad")
        longitude = page.get_by_label("Längengrad")
        radius = page.get_by_label("Radius in Metern")
        expect(latitude).to_have_value("50.1234")
        expect(longitude).to_have_value("7.12")
        self.assertEqual(tile_requests, [])

        page.get_by_role("button", name="Auf Karte bearbeiten", exact=True).press("Enter")
        map_region = page.locator("#wifi-map")
        north = page.get_by_role("button", name="1 m nach Norden", exact=True)
        expect(map_region).to_be_focused()
        expect(map_region.locator("img.leaflet-tile-loaded").first).to_be_visible()
        self.assertTrue(tile_requests)
        self.assert_layout(page, page.locator("form.wifi-form"), map_region, north, latitude, longitude, radius)

        map_region.click(position={"x": 75, "y": 100})
        map_latitude = float(latitude.input_value())
        map_longitude = longitude.input_value()
        self.assertNotEqual(map_latitude, 50.1234)
        self.assertNotEqual(float(map_longitude), 7.12)
        north.press("Enter")
        updated_latitude = latitude.input_value()
        self.assertAlmostEqual((float(updated_latitude) - map_latitude) * 111195, 1, delta=0.02)
        expect(longitude).to_have_value(map_longitude)
        radius.fill("175")
        self.save(page, "Standort speichern")

        place.get_by_role("link", name="Standort bearbeiten", exact=True).press("Enter")
        page.wait_for_load_state("networkidle")
        self.assertEqual(float(latitude.input_value()), float(updated_latitude))
        self.assertEqual(float(longitude.input_value()), float(map_longitude))
        expect(radius).to_have_value("175")
        page.get_by_role("link", name="Abbrechen", exact=True).press("Enter")
        page.wait_for_load_state("networkidle")

    def check_known_places(self, page, tile_requests):
        page.goto(self.live_server_url + reverse("master_data"))
        page.get_by_role("link", name="Bekannte Orte", exact=False).press("Enter")
        page.wait_for_load_state("networkidle")
        heading = page.get_by_role("heading", name="Bekannte Orte", exact=True)
        expect(heading).to_be_visible()
        add_place = page.get_by_role("link", name="Ort anlegen", exact=True)
        add_place.press("Enter")
        page.wait_for_load_state("networkidle")

        name = page.get_by_label("Name des Orts")
        ssids = page.get_by_label("WLAN-Namen (SSIDs)")
        home = page.get_by_role("checkbox", name="Als Zuhause festlegen", exact=True)
        latitude = page.get_by_label("Breitengrad")
        longitude = page.get_by_label("Längengrad")
        radius = page.get_by_label("Radius in Metern")
        save_place = page.get_by_role("button", name="Ort speichern", exact=True)
        name.fill("Testhaus")
        page.keyboard.press("Tab")
        expect(ssids).to_be_focused()
        page.keyboard.insert_text("Testnetz-Haus")
        page.keyboard.press("Tab")
        expect(home).to_be_focused()
        page.keyboard.press("Space")
        expect(home).to_be_checked()
        latitude.fill("50,1234")
        longitude.fill("7.12")
        expect(radius).to_have_value("150")
        self.assert_layout(page, page.locator("form.wifi-form"), name, ssids, home, latitude, longitude, save_place)
        self.save(page, "Ort speichern")

        place = page.get_by_role("region", name="Testhaus", exact=True)
        edit_place = place.get_by_role("link", name="Ort bearbeiten", exact=True)
        expect(place.get_by_text("Standort von Testhaus", exact=True)).to_be_visible()
        edit_place.press("Enter")
        page.wait_for_load_state("networkidle")
        expect(ssids).to_have_value("Testnetz-Haus")
        ssids.press("End")
        ssids.press("Enter")
        page.keyboard.insert_text("Testnetz-Gast")
        expect(ssids).to_have_value("Testnetz-Haus\nTestnetz-Gast")
        self.save(page, "Ort speichern")

        edit_place.press("Enter")
        page.wait_for_load_state("networkidle")
        expect(ssids).to_have_value("Testnetz-Haus\nTestnetz-Gast")
        name.fill("Testhaus am Park")
        self.assert_layout(page, page.locator("form.wifi-form"), name, ssids, save_place)
        self.save(page, "Ort speichern")

        expect(place).to_have_count(0)
        place = page.get_by_role("region", name="Testhaus am Park", exact=True)
        self.edit_location(page, place, tile_requests)

        add_area = place.get_by_role("link", name="Bereich hinzufügen", exact=True)
        add_area.press("Enter")
        page.wait_for_load_state("networkidle")
        page.get_by_label("Name des Bereichs").fill("Garten")
        latitude.fill("50,1239")
        longitude.fill("7.121")
        radius.fill("75")
        self.save(page, "Bereich speichern")

        page.reload()
        expect(heading).to_be_visible()
        for text in ("Testnetz-Haus", "Testnetz-Gast", "Als Zuhause festgelegt", "Radius 175 m", "Radius 75 m"):
            expect(place.get_by_text(text, exact=True)).to_be_visible()
        expect(place.get_by_role("heading", name="Garten", exact=True)).to_be_visible()
        edit_areas = place.get_by_role("link", name="Bereich bearbeiten", exact=True)
        expect(edit_areas).to_have_count(2)
        self.assert_layout(page, place, add_place, add_area, edit_areas.first, edit_areas.last)

    def test_known_places(self):
        user = get_user_model().objects.create_user(username="known-places-browser")
        account = Account.objects.create(user=user, module_keys=["timeline"])
        self.client.force_login(user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

        local_origin = urlsplit(self.live_server_url)
        tile_requests = []
        unexpected_requests = []
        network_errors = []
        script_errors = []

        def restrict_requests(route):
            url = urlsplit(route.request.url)
            if (url.scheme, url.netloc) == (local_origin.scheme, local_origin.netloc):
                route.continue_()
            elif url.hostname == TILE_HOST and route.request.resource_type == "image":
                tile_requests.append(url.path)
                route.fulfill(content_type="image/svg+xml", body=TILE_IMAGE)
            else:
                unexpected_requests.append(route.request.url)
                route.abort()

        def record_response(response):
            if response.status >= 400:
                network_errors.append((response.url, response.status))

        def record_failed_request(request):
            if urlsplit(request.url).hostname == TILE_HOST and request.failure == "net::ERR_ABORTED":
                return  # Leaflet can cancel tiles when it resizes or navigates away.
            network_errors.append((request.url, request.failure))

        def record_console(message):
            if message.type == "error":
                script_errors.append(message.text)

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                context = browser.new_context(
                    viewport={"width": 390, "height": 900}, color_scheme="light", service_workers="block",
                )
                context.add_cookies([{
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": session.session_key,
                    "url": self.live_server_url,
                }])
                context.route("**/*", restrict_requests)
                page = context.new_page()
                page.on("response", record_response)
                page.on("requestfailed", record_failed_request)
                page.on("console", record_console)
                page.on("pageerror", lambda error: script_errors.append(str(error)))
                self.check_known_places(page, tile_requests)
                self.assertEqual(unexpected_requests, [])
                self.assertEqual(network_errors, [])
                self.assertEqual(script_errors, [])
            finally:
                browser.close()
