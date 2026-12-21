window.enableVacationPlaceSearch = (search, choosePlace) => {
  if (!search) return;
  const query = search.querySelector('input[type="search"]');
  const submit = search.querySelector("[data-place-search-submit]");
  const status = search.querySelector("[data-place-search-status]");
  const results = search.querySelector("[data-place-search-results]");
  let pending = null;

  const clearResults = () => {
    results.replaceChildren();
    results.hidden = true;
  };

  const findPlaces = async () => {
    const term = query.value.trim();
    if (pending) return;
    if (term.length < 2) {
      status.textContent = "Gib mindestens zwei Zeichen ein.";
      query.focus();
      return;
    }

    clearResults();
    status.textContent = "Orte werden gesucht …";
    const controller = new AbortController();
    pending = controller;
    const timeout = setTimeout(() => controller.abort(), 8000);
    const url = new URL("https://photon.komoot.io/api/");
    url.search = new URLSearchParams({q: term, limit: "6", lang: "de"});
    try {
      const response = await fetch(url, {
        signal: controller.signal,
        credentials: "omit",
        referrerPolicy: "no-referrer",
        redirect: "error",
      });
      if (!response.ok) throw new Error("Place search unavailable");
      const data = await response.json();
      if (pending !== controller) return;
      const seen = new Set();
      for (const {geometry, properties} of data.features.slice(0, 6)) {
        if (geometry?.type !== "Point" || !properties) continue;
        const [longitude, latitude] = geometry.coordinates;
        if (!Number.isFinite(latitude) || Math.abs(latitude) > 90
            || !Number.isFinite(longitude) || Math.abs(longitude) > 180) continue;
        const {name, street, housenumber, postcode, city, state, country} = properties;
        const address = [street, housenumber].filter(Boolean).join(" ");
        const locality = [postcode, city].filter(Boolean).join(" ");
        const label = [...new Set([name, address, locality, state, country].filter(Boolean))].join(", ");
        const identifier = JSON.stringify([label, latitude, longitude]);
        if (!label || seen.has(identifier)) continue;
        seen.add(identifier);
        const item = document.createElement("li");
        const button = document.createElement("button");
        button.className = "button secondary";
        button.type = "button";
        button.textContent = label;
        button.addEventListener("click", () => {
          choosePlace(L.latLng(latitude, longitude));
          status.textContent = `${label} auf der Karte ausgewählt.`;
        });
        item.append(button);
        results.append(item);
      }
      results.hidden = !results.childElementCount;
      status.textContent = results.hidden ? "Keine Orte gefunden." : "Wähle einen Ort aus der Liste.";
    } catch {
      if (pending === controller) {
        clearResults();
        status.textContent = "Die Ortssuche ist gerade nicht verfügbar. Du kannst einen Ort auf der Karte wählen oder Koordinaten eingeben.";
      }
    } finally {
      clearTimeout(timeout);
      if (pending === controller) pending = null;
    }
  };

  submit.addEventListener("click", findPlaces);
  query.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.isComposing) {
      event.preventDefault();
      findPlaces();
    }
  });
  query.addEventListener("input", () => {
    pending?.abort();
    pending = null;
    clearResults();
    status.textContent = "";
  });
  search.hidden = false;
};