(() => {
  const container = document.querySelector("[data-location-map]");
  const received = document.getElementById("location-received-data");
  const previewData = document.getElementById("location-section-data");
  if (!container || !window.L || (!received && !previewData)) return;

  const L = window.L;
  container.hidden = false;
  const map = L.map(container, {
    attributionControl: false,
    fadeAnimation: false,
    markerZoomAnimation: false,
    zoomAnimation: false,
    scrollWheelZoom: false,
    preferCanvas: true,
  }).setView([0, 0], 1);
  L.control.scale({imperial: false}).addTo(map);
  const layer = L.featureGroup().addTo(map);
  const background = document.querySelector("[data-location-background]");
  const toggle = background.querySelector("input");
  const warning = background.querySelector("[role=status]");
  const streets = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-Mitwirkende',
    maxZoom: 19,
  });
  const credits = L.control.attribution({prefix: false});
  streets.on("tileerror", () => { if (map.hasLayer(streets)) warning.hidden = false; });
  toggle.checked = false;
  toggle.addEventListener("change", () => {
    if (toggle.checked) {
      credits.addTo(map);
      streets.addTo(map);
    } else {
      streets.remove();
      credits.remove();
      warning.hidden = true;
    }
  });
  const ink = () => getComputedStyle(container).getPropertyValue("--green").trim();

  function draw(sections) {
    layer.clearLayers();
    const reference = sections[0]?.[0]?.[1];
    if (reference === undefined) {
      background.hidden = true;
      container.hidden = true;
      return;
    }
    background.hidden = false;
    container.hidden = false;
    map.invalidateSize();
    const color = ink();
    for (const section of sections) {
      let adjacent = reference;
      const points = section.map(([latitude, longitude]) => {
        adjacent = longitude + 360 * Math.round((adjacent - longitude) / 360);
        return [latitude, adjacent];
      });
      if (points.length === 1) {
        L.circleMarker(points[0], {color, radius: 5, fillOpacity: 0.8}).addTo(layer);
      } else {
        L.polyline(points, {color, weight: 4}).addTo(layer);
      }
    }
    map.fitBounds(layer.getBounds(), {padding: [28, 28], maxZoom: 16, animate: false});
  }

  if (received) {
    draw(JSON.parse(received.textContent));
    window.addEventListener("pagehide", (event) => {
      if (event.persisted) container.hidden = true;
    });
    window.addEventListener("pageshow", (event) => {
      if (event.persisted) window.location.reload();
    });
    return;
  }

  const scope = document.querySelector("[data-location-preview]");
  const sections = JSON.parse(previewData.textContent);
  const status = scope.querySelector("[data-location-status]");
  const days = Array.from(scope.querySelectorAll("[data-location-day]"));
  const showSelected = scope.querySelector("[data-location-selected]");
  const inspectAll = scope.querySelector("[data-location-inspect-all]");

  function showPreview() {
    const selection = [];
    for (const day of days) {
      if (!day.querySelector("input[name=day]").checked) continue;
      for (const checkbox of day.querySelectorAll("input[name=section]:checked")) {
        selection.push(sections[checkbox.value]);
      }
    }
    status.textContent = selection.length
      ? `Freigabevorschau · ${selection.length} ${selection.length === 1 ? "Abschnitt" : "Abschnitte"}`
      : "Markiere die Abschnitte, die in der Freigabevorschau erscheinen sollen.";
    draw(selection);
  }

  function inspect(selection, description) {
    status.textContent = description;
    draw(selection);
    container.focus();
  }

  showSelected.hidden = false;
  showSelected.addEventListener("click", showPreview);
  inspectAll.hidden = false;
  inspectAll.addEventListener("click", () => {
    inspect(Object.values(sections), "Eigene aufgezeichnete Abschnitte zur Prüfung");
  });
  for (const control of scope.querySelectorAll("[data-location-inspect]")) {
    control.hidden = false;
    control.addEventListener("click", () => {
      inspect([sections[control.dataset.locationInspect]], "Eigener aufgezeichneter Abschnitt zur Prüfung");
    });
  }
  for (const [selector, checked] of [["days-select", true], ["days-clear", false]]) {
    const control = scope.querySelector(`[data-location-${selector}]`);
    control.hidden = false;
    control.addEventListener("click", () => {
      for (const day of days) day.querySelector("input[name=day]").checked = checked;
      showPreview();
    });
  }
  const selectSections = scope.querySelector("[data-location-sections-select]");
  selectSections.hidden = false;
  selectSections.addEventListener("click", () => {
    for (const day of days) {
      if (!day.querySelector("input[name=day]").checked) continue;
      for (const section of day.querySelectorAll("input[name=section]")) section.checked = true;
    }
    showPreview();
  });
  scope.addEventListener("change", (event) => {
    if (event.target.name === "section" || event.target.name === "day") showPreview();
  });
  showPreview();
})();
