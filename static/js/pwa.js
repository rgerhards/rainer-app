"use strict";

/*
 * Installierbare Web-App: registriert den Service Worker, zeigt den
 * Verbindungsstatus und verhindert, dass Formulare offline ins Leere gesendet
 * werden. Die Seiten funktionieren ohne dieses Skript unverändert.
 */
{
  const config = document.getElementById("pwa-config");
  const worker = config ? config.dataset.worker : "";

  if ("serviceWorker" in navigator && worker && window.isSecureContext) {
    navigator.serviceWorker.register(worker, {scope: "/"}).catch(() => {});
  }

  const banner = document.createElement("p");
  banner.className = "connection-status";
  banner.setAttribute("role", "status");
  banner.hidden = true;
  document.body.prepend(banner);

  const formatter = new Intl.DateTimeFormat("de-DE", {dateStyle: "medium", timeStyle: "short"});

  async function savedLabel() {
    if (!("caches" in window)) {
      return "";
    }
    try {
      const cached = await caches.match(location.href, {cacheName: "rainer-pages"});
      const saved = cached && Number(cached.headers.get("X-Rainer-Saved"));
      return saved ? ` Gespeicherter Stand vom ${formatter.format(new Date(saved))}.` : "";
    } catch (error) {
      return "";
    }
  }

  async function update() {
    if (navigator.onLine) {
      banner.hidden = true;
      return;
    }
    banner.textContent = "Offline: Du siehst gespeicherte Seiten, Änderungen sind erst wieder online möglich."
      + await savedLabel();
    banner.hidden = false;
  }

  window.addEventListener("online", update);
  window.addEventListener("offline", update);
  window.addEventListener("pageshow", event => {
    if (event.persisted) location.reload();
  });
  update();

  document.addEventListener("submit", event => {
    const form = event.target;
    if (navigator.onLine) {
      if (form.matches(".logout-form, [data-clear-profile]") && navigator.serviceWorker?.controller) {
        // Zusätzlich zu Clear-Site-Data, das nicht jeder Browser umsetzt.
        navigator.serviceWorker.controller.postMessage("rainer:clear");
      }
      return;
    }
    event.preventDefault();
    let notice = form.querySelector(".offline-submit");
    if (!notice) {
      notice = document.createElement("p");
      notice.className = "offline-submit";
      notice.setAttribute("role", "alert");
      form.prepend(notice);
    }
    notice.textContent = "Keine Verbindung. Deine Eingaben bleiben auf dieser Seite erhalten; sende sie erneut, sobald du wieder online bist.";
  }, true);
}
