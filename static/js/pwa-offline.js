"use strict";

/* Offline-Seite: listet die auf diesem Gerät gespeicherten Seiten je Modul. */
{
  const list = document.getElementById("offline-pages");
  const titles = JSON.parse(document.getElementById("offline-modules").textContent);
  const formatter = new Intl.DateTimeFormat("de-DE", {dateStyle: "medium", timeStyle: "short"});

  function moduleTitle(path) {
    if (path === "/") {
      return "Startseite";
    }
    const prefix = Object.keys(titles).find(key => path.startsWith(key));
    return prefix ? titles[prefix] : "Weitere";
  }

  async function show() {
    if (!list || !("caches" in window) || !(await caches.has("rainer-pages"))) {
      return;
    }
    // Keep titles readable for pages cached before the rename too.
    const titleSuffixes = [` · ${list.dataset.appName}`, " · Rainer"];
    const cache = await caches.open("rainer-pages");
    const groups = new Map();
    for (const request of await cache.keys()) {
      const response = await cache.match(request);
      const url = new URL(request.url);
      const group = moduleTitle(url.pathname);
      if (!groups.has(group)) {
        groups.set(group, []);
      }
      groups.get(group).push({
        url: url.pathname + url.search,
        title: decodeURIComponent(response.headers.get("X-Rainer-Title") || "") || url.pathname,
        saved: Number(response.headers.get("X-Rainer-Saved") || 0),
      });
    }
    if (!groups.size) {
      return;
    }
    list.replaceChildren();
    for (const [group, pages] of [...groups].sort((a, b) => a[0].localeCompare(b[0], "de"))) {
      const section = document.createElement("section");
      const heading = document.createElement("h2");
      heading.textContent = group;
      const items = document.createElement("ul");
      items.className = "offline-list";
      pages.sort((a, b) => b.saved - a.saved);
      for (const page of pages) {
        const item = document.createElement("li");
        const link = document.createElement("a");
        link.href = page.url;
        const suffix = titleSuffixes.find(value => page.title.endsWith(value));
        link.textContent = suffix ? page.title.slice(0, -suffix.length) : page.title;
        const time = document.createElement("small");
        time.textContent = page.saved ? `Stand ${formatter.format(new Date(page.saved))}` : "";
        item.append(link, time);
        items.append(item);
      }
      section.append(heading, items);
      list.append(section);
    }
  }

  show();
  window.addEventListener("online", () => {
    document.getElementById("offline-retry").hidden = false;
  });
}
