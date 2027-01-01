"""Run with manage.py test timeline.browser_routing_comparison and Playwright Chromium."""

from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from unittest.mock import patch
from uuid import uuid4

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import expect, sync_playwright

from core.tests.profiles import full_account

from .browser_known_places import TILE_HOST, TILE_IMAGE


@override_settings(
    OSRM_URL="http://127.0.0.1:5000", VALHALLA_URL="http://127.0.0.1:8002",
    DIARY_ROUTER_USER="routing-comparison-browser",
)
class Browser(StaticLiveServerTestCase):
    @patch("timeline.maps.timed_track_segments")
    @patch("timeline.maps.timed_health_segments")
    def test_compare_matches_on_the_day_map(self, health, tracks):
        begin = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
        for offset, source in enumerate((health, tracks)):
            source.return_value = ([[
                (begin + timedelta(seconds=index * 35), [49.78 + index * .003, 9.93 + offset * .01])
                for index in range(3)
            ]], False)
        user = get_user_model().objects.create_user(username="routing-comparison-browser")
        account = full_account(user=user)
        self.client.force_login(user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

        gps = [(49.79, 9.935), (49.792, 9.938), (49.794, 9.941)]
        session_id = uuid4()
        for index, (latitude, longitude) in enumerate(gps):
            apps.get_model("lunch", "LocationDiaryPoint").objects.create(
                account=account, session_id=session_id, point_id=uuid4(), accuracy=8,
                recorded_at=begin + timedelta(seconds=index * 35), latitude=latitude, longitude=longitude,
            )
        origin = urlsplit(self.live_server_url)
        day = begin.date().isoformat()
        day_url = self.live_server_url + reverse("timeline:overview") + "?tag=" + day
        comparison_url = self.live_server_url + reverse("timeline:routing_comparison") + "?tag=" + day
        comparison_requests = []
        bad_requests = []
        errors = []
        fixture = {"providers": {
            "osrm": {
                "lines": [gps], "sections": 1, "distance_m": 780, "calculation_ms": 320, "pending": False,
            },
            "valhalla": {
                "lines": [[gps[0], (49.7925, 9.939), gps[2]]],
                "sections": 1, "distance_m": 910, "calculation_ms": 490, "pending": False,
            },
        }}

        def restrict_requests(route):
            url = urlsplit(route.request.url)
            if route.request.url == comparison_url:
                comparison_requests.append(url.query)
                route.fulfill(json=fixture)
            elif (url.scheme, url.netloc) == (origin.scheme, origin.netloc):
                route.continue_()
            elif url.hostname == TILE_HOST and route.request.resource_type == "image":
                route.fulfill(content_type="image/svg+xml", body=TILE_IMAGE)
            else:
                bad_requests.append(route.request.url)
                route.abort()

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                context = browser.new_context(
                    viewport={"width": 390, "height": 900}, color_scheme="light", service_workers="block",
                )
                context.add_cookies([{
                    "name": settings.SESSION_COOKIE_NAME, "value": session.session_key, "url": self.live_server_url,
                }])
                context.route("**/*", restrict_requests)
                page = context.new_page()
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("console", lambda event: errors.append(event.text) if event.type == "error" else None)
                page.on("response", lambda resp: errors.append((resp.url, resp.status)) if resp.status >= 400 else None)
                page.goto(day_url)
                self.check_source_visibility(page)
                ordinary = page.locator("#timeline-path-mode")
                self.assertTrue(ordinary.count(), (page.url, errors, page.locator("body").inner_text()[:500]))
                ordinary.select_option("foot")
                router = page.locator("#timeline-diary-router")
                osrm_router = router.get_by_role("button", name="OSRM", exact=True)
                valhalla_router = router.get_by_role("button", name="Valhalla", exact=True)
                expect(osrm_router).to_have_attribute("aria-pressed", "true")
                editor = page.locator("#diary-map-edit")
                editor.press("Enter")
                expect(router).to_be_hidden()
                editor.press("Enter")
                expect(router).to_be_visible()
                self.check_router_layout(page, router, valhalla_router)
                scale = page.locator("#timeline-map .leaflet-control-scale-line")
                initial_scale = scale.inner_text()
                page.locator("#timeline-map .leaflet-control-zoom-in").press("Enter")
                expect(scale).not_to_have_text(initial_scale)
                zoomed_scale = scale.inner_text()
                valhalla_router.press("Enter")
                expect(page).to_have_url(day_url + "#timeline-map-panel")
                expect(valhalla_router).to_have_attribute("aria-pressed", "true")
                expect(scale).to_have_text(zoomed_scale)
                expect(ordinary).to_have_value("foot")
                toggle = page.locator("#timeline-comparison-toggle")
                expect(toggle).to_have_text("Glättung vergleichen")
                self.assertEqual(comparison_requests, [])
                toggle.press("Enter")
                expect(router).to_be_hidden()
                osrm = page.locator("#timeline-map .timeline-comparison-line-osrm")
                valhalla = page.locator("#timeline-map .timeline-comparison-line-valhalla")
                expect(osrm).to_have_count(1)
                expect(valhalla).to_have_count(1)
                expect(page.locator("#timeline-comparison-osrm")).to_contain_text("1 Abschnitt · 0,8 km")
                expect(page.locator("#timeline-comparison-valhalla")).to_contain_text("1 Abschnitt · 0,9 km")
                self.assertEqual(len(comparison_requests), 1)
                comparison = page.get_by_label("Autofahrten im Standorttagebuch", exact=True)
                expect(comparison).to_have_value("both")
                map_pane = page.locator("#timeline-map .leaflet-map-pane")
                transform = map_pane.evaluate("el => getComputedStyle(el).transform")
                comparison.press("Home")
                expect(osrm).to_have_count(0)
                expect(valhalla).to_have_count(0)
                comparison.select_option("osrm")
                expect(osrm).to_have_count(1)
                expect(valhalla).to_have_count(0)
                comparison.select_option("valhalla")
                expect(osrm).to_have_count(0)
                expect(valhalla).to_have_count(1)
                self.assertEqual(map_pane.evaluate("el => getComputedStyle(el).transform"), transform)
                for width in (320, 390, 1440):
                    for scheme in ("light", "dark"):
                        for size in ("100%", "200%"):
                            with self.subTest(width=width, scheme=scheme, size=size):
                                page.set_viewport_size({"width": width, "height": 900})
                                page.emulate_media(color_scheme=scheme)
                                page.evaluate("size => document.documentElement.style.fontSize = size", size)
                                expect(comparison).to_be_visible()
                                self.assertGreaterEqual(comparison.bounding_box()["height"], 44)
                                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"),
                                                page.evaluate("""[...document.querySelectorAll('body *')]
                                                  .filter(e => e.offsetWidth && e.getBoundingClientRect().right > innerWidth
                                                    && !e.closest('.leaflet-container'))
                                                  .map(e => [e.tagName,e.id,e.className,e.offsetWidth]).slice(0,12)"""))
                toggle.press("Enter")
                expect(comparison).to_be_hidden()
                expect(ordinary).to_have_value("foot")
                expect(valhalla).to_have_count(0)
                page.goto(day_url + "&vergleich=1")
                expect(comparison).to_have_value("both")
                expect(osrm).to_have_count(1)
                expect(valhalla).to_have_count(1)
                toggle.press("Enter")
                expect(valhalla_router).to_have_attribute("aria-pressed", "true")
                osrm_router.press("Enter")
                expect(page).to_have_url(day_url + "#timeline-map-panel")
                expect(osrm_router).to_have_attribute("aria-pressed", "true")
                self.assertEqual(errors, [])
                self.assertEqual(bad_requests, [])
            finally:
                browser.close()

    def check_source_visibility(self, page):
        controls = page.locator("#timeline-source-visibility")
        diary, health, tracks = [
            controls.locator(f'input[data-source-key="{key}"]') for key in ("diary", "health", "tracks")
        ]
        expect(diary).to_be_checked()
        expect(health).not_to_be_checked()
        expect(tracks).not_to_be_checked()
        def check_layers(key, visible):
            panes = page.locator(f"#timeline-map .timeline-source-layer-{key}")
            self.assertGreater(panes.count(), 0)
            self.assertTrue(panes.evaluate_all(
                "(panes, visible) => panes.every(el => (getComputedStyle(el).display !== 'none') === visible)",
                visible,
            ))
        check_layers("diary", True)
        check_layers("tracks", False)
        check_layers("health", False)
        health.press("Space")
        tracks.check()
        diary.uncheck()
        check_layers("diary", False)
        check_layers("tracks", True)
        check_layers("health", True)
        page.reload()
        expect(health).to_be_checked()
        expect(tracks).to_be_checked()
        expect(diary).not_to_be_checked()
        check_layers("diary", False)
        check_layers("health", True)
        for width in (320, 390, 1440):
            page.set_viewport_size({"width": width, "height": 900})
            for theme in ("light", "dark"):
                page.emulate_media(color_scheme=theme)
                page.evaluate("document.documentElement.style.fontSize = '200%'")
                self.assertTrue(controls.evaluate("el => el.scrollWidth <= el.clientWidth"))
        page.evaluate("document.documentElement.style.removeProperty('font-size')")
        page.set_viewport_size({"width": 390, "height": 900})
        page.emulate_media(color_scheme="light")
        diary.check()
        health.uncheck()
        tracks.uncheck()

    def check_router_layout(self, page, router, button):
        for width in (320, 390, 1440):
            for scheme in ("light", "dark"):
                with self.subTest(router_width=width, scheme=scheme):
                    page.set_viewport_size({"width": width, "height": 900})
                    page.emulate_media(color_scheme=scheme)
                    page.evaluate("document.documentElement.style.fontSize = '200%'")
                    self.assertGreaterEqual(button.bounding_box()["height"], 44)
                    self.assertTrue(router.evaluate("el => el.scrollWidth <= el.clientWidth"))
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        page.set_viewport_size({"width": 390, "height": 900})
        page.emulate_media(color_scheme="light")
        page.evaluate("document.documentElement.style.removeProperty('font-size')")
