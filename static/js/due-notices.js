(() => {
  const region = document.querySelector(".due-notices");
  const link = region.querySelector("a");
  let pending;

  async function refresh() {
    if (document.hidden || pending) return;
    pending = new AbortController();
    const timeout = setTimeout(() => pending.abort(), 15000);
    try {
      const response = await fetch(region.dataset.summary, {
        cache: "no-store", signal: pending.signal,
      });
      if (response.redirected || [401, 403, 404].includes(response.status)) {
        link.hidden = true;
        return;
      }
      if (!response.ok) return;
      const { total, title } = await response.json();
      link.hidden = !total;
      if (!total) return;
      const label = total === 1 ? "Erinnerung fällig" : total + " fällige Hinweise";
      // Avoid repeating an unchanged announcement to assistive technology.
      if (link.firstElementChild.textContent !== label) link.firstElementChild.textContent = label;
      const preview = link.querySelector("span");
      if (preview.textContent !== title) preview.textContent = title;
    } catch {
      // Keep the last known warning during a temporary connection failure.
    } finally {
      clearTimeout(timeout);
      pending = null;
    }
  }

  window.addEventListener("pageshow", refresh);
  window.addEventListener("online", refresh);
  document.addEventListener("visibilitychange", refresh);
  setInterval(refresh, 30000);
  refresh();
})();
