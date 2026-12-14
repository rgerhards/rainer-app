/* Service Worker der Rainer-App. Wird von core/pwa.py mit Konfiguration ausgeliefert. */
"use strict";

const CONFIG = {{ config|safe }};
const VERSION = "__VERSION__";
const SHELL_CACHE = `rainer-shell-${VERSION}`;
const PAGE_CACHE = "rainer-pages";
const IMAGE_CACHE = "rainer-images";
const MAX_AGE = CONFIG.maxAgeDays * 86400000;

self.addEventListener("install", event => {
  event.waitUntil(
    caches.open(SHELL_CACHE)
      .then(cache => cache.addAll(CONFIG.shell.map(url => new Request(url, {cache: "reload"}))))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    const names = await caches.keys();
    await Promise.all(names
      .filter(name => name.startsWith("rainer-shell-") && name !== SHELL_CACHE)
      .map(name => caches.delete(name)));
    await prune(PAGE_CACHE, CONFIG.pageLimit);
    await prune(IMAGE_CACHE, CONFIG.imageLimit);
    await self.clients.claim();
  })());
});

self.addEventListener("message", event => {
  if (event.data === "rainer:clear") {
    event.waitUntil(clearPersonalData());
  }
});

function clearPersonalData() {
  return Promise.all([caches.delete(PAGE_CACHE), caches.delete(IMAGE_CACHE)]);
}

function offlineAllowed(path) {
  return path === CONFIG.home || CONFIG.prefixes.some(prefix => path.startsWith(prefix));
}

function savedAt(response) {
  return Number(response.headers.get("X-Rainer-Saved") || 0);
}

async function prune(name, limit) {
  const cache = await caches.open(name);
  const entries = [];
  for (const request of await cache.keys()) {
    const response = await cache.match(request);
    entries.push({request, saved: response ? savedAt(response) : 0});
  }
  entries.sort((a, b) => b.saved - a.saved);
  const now = Date.now();
  await Promise.all(entries
    .filter((entry, index) => index >= limit || now - entry.saved > MAX_AGE)
    .map(entry => cache.delete(entry.request)));
}

async function store(name, request, response, extra = {}) {
  const headers = new Headers(response.headers);
  headers.set("X-Rainer-Saved", String(Date.now()));
  for (const [key, value] of Object.entries(extra)) {
    headers.set(key, value);
  }
  const body = await response.blob();
  const cache = await caches.open(name);
  await cache.put(request, new Response(body, {status: response.status, statusText: response.statusText, headers}));
}

function pageTitle(html) {
  const match = /<title>([^<]*)<\/title>/i.exec(html);
  return match ? match[1].replace(/&amp;/g, "&").replace(/&middot;|&#183;/g, "·").trim() : "";
}

async function fresh(response) {
  return response && Date.now() - savedAt(response) <= MAX_AGE ? response : undefined;
}

async function navigate(event) {
  const request = event.request;
  const url = new URL(request.url);
  const cacheable = offlineAllowed(url.pathname);
  try {
    const response = await fetch(request);
    const final = new URL(response.url || request.url);
    if (response.redirected && final.pathname.startsWith(CONFIG.loginPrefix)) {
      // Sitzung abgelaufen oder beendet: keine persönlichen Daten mehr vorhalten.
      await clearPersonalData();
    } else if (cacheable && response.ok && !response.redirected
        && (response.headers.get("Content-Type") || "").startsWith("text/html")) {
      const copy = response.clone();
      event.waitUntil(copy.text().then(html => store(
        PAGE_CACHE, request.url, new Response(html, copy),
        {"X-Rainer-Title": encodeURIComponent(pageTitle(html))},
      )));
    }
    return response;
  } catch (error) {
    if (cacheable) {
      const cached = await fresh(await (await caches.open(PAGE_CACHE)).match(request.url));
      if (cached) {
        return cached;
      }
    }
    return (await caches.match(CONFIG.offlinePage)) || Response.error();
  }
}

async function image(event) {
  const request = event.request;
  try {
    const response = await fetch(request);
    if (response.ok && response.type === "basic") {
      event.waitUntil(store(IMAGE_CACHE, request.url, response.clone()));
    }
    return response;
  } catch (error) {
    const cached = await fresh(await (await caches.open(IMAGE_CACHE)).match(request.url));
    return cached || Response.error();
  }
}

async function shell(request) {
  const cached = await caches.match(request, {cacheName: SHELL_CACHE});
  if (cached) {
    return cached;
  }
  const response = await fetch(request);
  if (response.ok) {
    const cache = await caches.open(SHELL_CACHE);
    await cache.put(request, response.clone());
  }
  return response;
}

self.addEventListener("fetch", event => {
  const request = event.request;
  if (request.method !== "GET") {
    return;
  }
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) {
    return;
  }
  if (request.mode === "navigate") {
    event.respondWith(navigate(event));
  } else if (url.pathname.startsWith(CONFIG.staticPrefix)) {
    event.respondWith(shell(request));
  } else if (request.destination === "image" && offlineAllowed(url.pathname)) {
    event.respondWith(image(event));
  }
});
