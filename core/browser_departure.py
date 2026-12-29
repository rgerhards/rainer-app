"""Run explicitly with manage.py test core.browser_departure and Playwright Chromium."""

from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.urls import reverse
from playwright.sync_api import expect, sync_playwright

from accounts.models import Account


class Browser(StaticLiveServerTestCase):
    def assert_layout(self, page, section, controls):
        for width in (320, 390, 1440):
            for scheme in ("light", "dark"):
                for font_size in ("100%", "200%"):
                    with self.subTest(width=width, scheme=scheme, font_size=font_size):
                        page.set_viewport_size({"width": width, "height": 900})
                        page.emulate_media(color_scheme=scheme)
                        page.evaluate("size => document.documentElement.style.fontSize = size", font_size)
                        page.evaluate("document.fonts.ready")
                        for control in controls:
                            expect(control).to_be_visible()
                        self.assertTrue(section.evaluate("el => el.scrollWidth <= el.clientWidth"))
                        widths = page.evaluate("() => [document.documentElement.scrollWidth, innerWidth]")
                        self.assertLessEqual(*widths)

    def test_departure_preferences(self):
        user = get_user_model().objects.create_user(username="departure-browser")
        account = Account.objects.create(user=user, module_keys=["timeline"])
        self.client.force_login(user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

        settings_url = self.live_server_url + reverse("app_settings")
        save_url = self.live_server_url + reverse("save_departure_preferences")
        local_origin = urlsplit(self.live_server_url)
        unexpected_requests = []
        network_errors = []
        script_errors = []

        def restrict_requests(route):
            url = urlsplit(route.request.url)
            if (url.scheme, url.netloc) == (local_origin.scheme, local_origin.netloc):
                route.continue_()
            else:
                unexpected_requests.append(route.request.url)
                route.abort()

        def record_response(response):
            if response.status >= 400:
                network_errors.append((response.url, response.status))

        def record_console(message):
            if message.type == "error":
                script_errors.append(message.text)

        def save(page):
            with page.expect_response(
                lambda response: response.url == save_url and response.request.method == "POST"
            ) as saved:
                page.keyboard.press("Enter")
            self.assertEqual(saved.value.status, 302)
            expect(page.get_by_text("Einstellungen für die Abfahrtsphase gespeichert.", exact=True)).to_be_visible()

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(
                viewport={"width": 390, "height": 900},
                color_scheme="light",
                service_workers="block",
            )
            try:
                context.add_cookies([{
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": session.session_key,
                    "url": self.live_server_url,
                }])
                context.route("**/*", restrict_requests)
                page = context.new_page()
                page.on("response", record_response)
                page.on("requestfailed", lambda request: network_errors.append((request.url, request.failure)))
                page.on("console", record_console)
                page.on("pageerror", lambda error: script_errors.append(str(error)))
                page.goto(settings_url)

                section = page.get_by_role("region", name="Abfahrtsphase im Standorttagebuch")
                enabled = section.get_by_role("checkbox", name="Abfahrtsphase aktivieren")
                duration = section.get_by_role("combobox", name="Dauer")
                interval = section.get_by_role("combobox", name="Messintervall")
                button = section.get_by_role("button", name="Abfahrtsphase speichern")
                expect(enabled).to_be_checked()
                expect(duration).to_have_value("5")
                expect(interval).to_have_value("60")

                enabled.focus()
                page.keyboard.press("Tab")
                expect(duration).to_be_focused()
                page.keyboard.press("ArrowDown")
                expect(duration).to_have_value("6")
                page.keyboard.press("Tab")
                expect(interval).to_be_focused()
                page.keyboard.press("ArrowDown")
                expect(interval).to_have_value("90")
                page.keyboard.press("Tab")
                expect(button).to_be_focused()
                save(page)
                page.reload()
                expect(enabled).to_be_checked()
                expect(duration).to_have_value("6")
                expect(interval).to_have_value("90")

                enabled.focus()
                page.keyboard.press("Space")
                expect(enabled).not_to_be_checked()
                for control in (duration, interval, button):
                    page.keyboard.press("Tab")
                    expect(control).to_be_focused()
                save(page)
                page.reload()
                expect(enabled).not_to_be_checked()
                expect(duration).to_have_value("6")
                expect(interval).to_have_value("90")
                self.assert_layout(page, section, (enabled, duration, interval, button))

                self.assertEqual(unexpected_requests, [])
                self.assertEqual(network_errors, [])
                self.assertEqual(script_errors, [])
            finally:
                browser.close()
