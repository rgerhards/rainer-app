/* Service Worker. Wird von core/pwa.py mit Konfiguration ausgeliefert. */
"use strict";

const CONFIG = {{ config|safe }};
const VERSION = "__VERSION__";
const SHELL_CACHE = `rainer-shell-${VERSION}`;
const PAGE_CACHE = "rainer-pages";
const IMAGE_CACHE = "rainer-images";
const PROFILE_CACHE = "rainer-profile";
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
    if (!names.includes(PROFILE_CACHE)) await clearPersonalData();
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

// Jede Löschung erhöht die Generation; ältere, noch laufende Schreibvorgänge
// verwerfen ihr Ergebnis, damit nach dem Abmelden nichts zurückkehrt.
let generation = 0;

function clearPersonalData() {
  generation += 1;
  return Promise.all([caches.delete(PAGE_CACHE), caches.delete(IMAGE_CACHE), caches.delete(PROFILE_CACHE)]);
}

// Never serve the previous account's pages after a change of account or modules.
async function selectProfile(response) {
  const profile = response.headers.get("X-Rainer-Profile");
  if (!profile) return;
  const current = await (await caches.open(PROFILE_CACHE)).match(CONFIG.home);
  if (!current || await current.text() !== profile) {
    await clearPersonalData();
    await (await caches.open(PROFILE_CACHE)).put(CONFIG.home, new Response(profile));
  }
}

function offlineAllowed(path) {
  if (CONFIG.privatePrefixes.some(prefix => path.startsWith(prefix))) return false;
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
  // Auch Seiten von Modulen löschen, die nicht mehr offline bereitstehen sollen.
  await Promise.all(entries
    .filter((entry, index) => !offlineAllowed(new URL(entry.request.url).pathname) || index >= limit || now - entry.saved > MAX_AGE)
    .map(entry => cache.delete(entry.request)));
}

async function store(name, request, response, started, extra = {}) {
  const headers = new Headers(response.headers);
  headers.set("X-Rainer-Saved", String(Date.now()));
  for (const [key, value] of Object.entries(extra)) {
    headers.set(key, value);
  }
  const body = await response.blob();
  if (started !== generation) {
    return;
  }
  const cache = await caches.open(name);
  if (started !== generation) return;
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
  let started = generation;
  try {
    const response = await fetch(request);
    if (started === generation) {
      await selectProfile(response);
      started = generation;
    }
    const final = new URL(response.url || request.url);
    if (final.pathname === CONFIG.loginPath) {
      // Anmeldeseite: Sitzung abgelaufen, beendet oder Kontowechsel. Keine
      // persönlichen Daten eines vorherigen Kontos mehr vorhalten.
      await clearPersonalData();
    } else if (response.headers.get("X-Rainer-Private") === "1") {
      // Private pages must stay online-only.
      event.waitUntil(caches.open(PAGE_CACHE).then(cache => cache.delete(request.url)));
    } else if (cacheable && response.headers.has("X-Rainer-Profile") && response.ok && !response.redirected
        && (response.headers.get("Content-Type") || "").startsWith("text/html")) {
      const copy = response.clone();
      event.waitUntil(copy.text().then(html => store(
        PAGE_CACHE, request.url, new Response(html, copy), started,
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
  const started = generation;
  try {
    const response = await fetch(request);
    if (response.redirected) {
      if (new URL(response.url).pathname === CONFIG.loginPath) {
        await clearPersonalData();
      }
    } else if (response.ok && response.headers.get("X-Rainer-Private") !== "1"
        && response.headers.has("X-Rainer-Profile") && response.type === "basic"
        && (response.headers.get("Content-Type") || "").startsWith("image/")) {
      event.waitUntil(store(IMAGE_CACHE, request.url, response.clone(), started));
    }
    return response;
  } catch (error) {
    const cached = await fresh(await (await caches.open(IMAGE_CACHE)).match(request.url));
    return cached || Response.error();
  }
}

// Statische Dateien: sofort aus dem Vorrat, im Hintergrund aktualisiert
// (stale-while-revalidate), damit geänderte Dateien beim nächsten Aufruf greifen.
async function shell(event) {
  const request = event.request;
  const cache = await caches.open(SHELL_CACHE);
  const cached = await cache.match(request);
  const update = fetch(request).then(async response => {
    if (response.ok && !response.redirected) {
      await cache.put(request, response.clone());
    }
    return response;
  });
  if (cached) {
    event.waitUntil(update.catch(() => {}));
    return cached;
  }
  return update;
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
    event.respondWith(shell(event));
  } else if (request.destination === "image" && offlineAllowed(url.pathname)) {
    event.respondWith(image(event));
  }
});
