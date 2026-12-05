"use strict";

{
  const details = document.getElementById("weight-measurements");
  const content = document.getElementById("weight-measurements-content");
  const status = document.getElementById("weight-measurements-status");
  const fallback = document.getElementById("weight-measurements-fallback");
  const fallbackLink = fallback.querySelector("a");
  const defaultUrl = fallbackLink.href;
  let pending;
  let loaded = false;

  fallback.hidden = true;

  async function load(url, focusHeading = false) {
    pending?.abort();
    const request = new AbortController();
    pending = request;
    fallback.hidden = true;
    content.setAttribute("aria-busy", "true");
    status.textContent = "Messverlauf wird geladen …";
    try {
      const fragmentUrl = new URL(url);
      fragmentUrl.searchParams.set("fragment", "1");
      const response = await fetch(fragmentUrl, {redirect: "error", cache: "no-store", signal: request.signal});
      if (!response.ok) throw new Error();
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      const result = page.getElementById("weight-measurement-results");
      if (!result) throw new Error();
      if (request.signal.aborted) return;
      content.replaceChildren(result);
      loaded = true;
      status.textContent = "Messverlauf geladen.";
      if (focusHeading && details.open) result.querySelector("h2").focus();
    } catch {
      if (request.signal.aborted) return;
      status.textContent = "Der Messverlauf konnte nicht geladen werden.";
      fallbackLink.href = url;
      fallback.hidden = false;
    } finally {
      if (pending === request) {
        pending = null;
        content.removeAttribute("aria-busy");
      }
    }
  }

  details.addEventListener("toggle", () => {
    if (details.open && !loaded && !pending) load(defaultUrl);
  });

  document.addEventListener("click", event => {
    const link = event.target.closest("a[data-weight-measurements]");
    if (!link || event.defaultPrevented || event.button !== 0 ||
        event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    details.open = true;
    load(link.href, true);
  });

  // The user can open the disclosure while the deferred script is still loading.
  if (details.open) load(defaultUrl);
}
