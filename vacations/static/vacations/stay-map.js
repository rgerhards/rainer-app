(() => {
  const data = document.getElementById("stay-tour-data");
  if (!data || !window.L) return;
  const initial = JSON.parse(data.textContent);
  const {point, label} = initial;
  const colors = ["#17634d", "#225fa0", "#814699", "#a45717", "#9d3f52"];
  const journey = document.getElementById("stay-journey");
  const journeySwitch = document.getElementById("stay-journey-switch");

  function makeMap(container, features, anchor) {
    container.hidden = false;
    const map = L.map(container, {minZoom: 0, maxZoom: 19, scrollWheelZoom: false});
    map.attributionControl.setPrefix(false);
    const bounds = features.getBounds();
    if (bounds.isValid()) {
      map.fitBounds(bounds, {padding: [18, 18], maxZoom: 14});
    } else {
      map.setView(anchor ?? [0, 0], anchor ? 14 : 2);
    }
    features.addTo(map);
    L.control.scale({imperial: false}).addTo(map);
    new ResizeObserver(() => {
      if (container.clientWidth) map.invalidateSize();
    }).observe(container);
    return map;
  }

  function addLines(features, entries, colorFor, reference) {
    for (const [index, entry] of entries.entries()) {
      for (const segment of entry.segments) {
        if (segment.length < 2) continue;
        let longitude = reference ?? segment[0][1];
        const points = segment.map(([lat, lng]) => {
          longitude = lng + 360 * Math.round((longitude - lng) / 360);
          return [lat, longitude];
        });
        const link = document.createElement("a");
        link.textContent = entry.title ?? entry.label;
        link.href = entry.url;
        L.polyline(points, {color: colorFor(entry, index), weight: 4}).bindPopup(link).addTo(features);
      }
    }
  }

  function showLocal({tours}) {
    if (!point && !tours.length) return;
    const local = L.featureGroup();
    addLines(local, tours, (_entry, index) => colors[index % colors.length], point?.[1]);
    if (point) {
      const name = document.createElement("span");
      name.textContent = label;
      L.circleMarker(point, {radius: 8, color: "#5c3b79", fillOpacity: .8}).bindPopup(name).addTo(local);
    }
    const map = makeMap(document.getElementById("stay-local-map"), local, point);
    const control = document.getElementById("stay-map-tiles");
    // A fitted Health view must not request third-party tiles.
    if (control && window.enableOptionalMapBackground && !tours.some((tour) => tour.health)) {
      window.enableOptionalMapBackground(map, control, document.getElementById("stay-map-status"));
      document.getElementById("stay-map-background").hidden = false;
    }
  }

  function updateTourList(result) {
    const distance = new Intl.NumberFormat("de-DE", {minimumFractionDigits: 1, maximumFractionDigits: 1});
    const summary = document.getElementById("stay-local-tour-summary");
    const target = document.getElementById("stay-local-tour-list");
    const more = document.getElementById("stay-local-tour-more");
    document.getElementById("stay-local-tour-limited").hidden = !result.limited;
    more.hidden = !result.more_url;
    if (result.more_url) more.href = result.more_url;
    summary.hidden = !result.tours.length;
    if (!result.tours.length) return;
    summary.textContent = `${result.tours.length} ${result.tours.length === 1 ? "Tour" : "Touren"} · ${distance.format(result.distance)} km`;
    target.replaceChildren(...result.tours.map((tour, index) => {
      const link = document.createElement("a");
      link.className = `lodging-row lodging-tour-row lodging-tour-row--${index % colors.length}`;
      link.href = tour.url;
      const title = document.createElement("strong");
      title.textContent = tour.title;
      const meters = document.createElement("span");
      meters.textContent = `${distance.format(tour.distance)} km`;
      link.append(title, meters);
      return link;
    }));
  }

  async function loadLocal() {
    const url = data.closest("[data-health-tours-url]")?.dataset.healthToursUrl;
    let result = initial;
    if (url) {
      const status = document.getElementById("stay-local-tour-status");
      status.hidden = false;
      status.textContent = "Aufgezeichnete Fußtouren werden geladen …";
      try {
        const response = await fetch(url, {cache: "no-store", headers: {Accept: "application/json"}});
        if (!response.ok || !response.headers.get("Content-Type")?.includes("application/json")) {
          throw new Error("Tour request failed");
        }
        result = await response.json();
        status.hidden = true;
      } catch {
        status.textContent = "Aufgezeichnete Fußtouren sind gerade nicht abrufbar.";
      }
    }
    updateTourList(result);
    showLocal(result);
  }

  loadLocal();
  if (!journeySwitch) return;
  const status = document.getElementById("stay-journey-status");
  const journeyMap = document.getElementById("stay-journey-map");
  let map, loaded, pending;
  document.getElementById("stay-journey-control").hidden = false;

  function showJourney() {
    if (!journeySwitch.checked) return;
    if (!map) {
      const paths = L.featureGroup();
      addLines(paths, loaded.timeline, () => "#4b5368", point?.[1]);
      addLines(paths, loaded.flights, (flight) => flight.direction === "return" ? "#a45717" : "#166989", point?.[1]);
      if (!paths.getBounds().isValid()) {
        status.textContent = loaded.limited ? "Im geladenen Ausschnitt liegt keine darstellbare An- oder Abreise vor."
          : "Für diese Reise liegen keine darstellbaren Wege zur An- oder Abreise vor.";
        return;
      }
      map = makeMap(journeyMap, paths, point);
      const control = document.getElementById("stay-journey-tiles");
      if (control && window.enableOptionalMapBackground) {
        window.enableOptionalMapBackground(map, control, document.getElementById("stay-journey-map-status"));
        document.getElementById("stay-journey-privacy").hidden = false;
      }
    }
    map.invalidateSize();
    status.textContent = loaded.limited || loaded.boundary_paths
      ? "Die Ansicht enthält einen Ausschnitt der aufgezeichneten Reisewege."
      : "Aufgezeichnete Reisewege";
  }

  journeySwitch.addEventListener("change", async () => {
    journey.hidden = !journeySwitch.checked;
    if (!journeySwitch.checked) return;
    if (loaded) {
      showJourney();
      return;
    }
    if (pending) return;
    pending = true;
    status.textContent = "An- und Abreise wird geladen …";
    try {
      const response = await fetch(journeySwitch.dataset.url, {headers: {Accept: "application/json"}});
      if (!response.ok) throw new Error("Journey request failed");
      loaded = await response.json();
      showJourney();
    } catch {
      status.textContent = "Die Reisewege konnten nicht geladen werden. Schalte die Ansicht erneut ein.";
    } finally {
      pending = false;
    }
  });
})();
