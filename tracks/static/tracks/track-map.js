(() => {
  const container = document.getElementById("track-map");
  const data = document.getElementById("track-geometry");
  if (!container || !data || !window.L) return;

  const editorJson = document.getElementById("track-end-editor");
  const editor = editorJson ? JSON.parse(editorJson.textContent) : null;
  const segments = editor ? editor.segments : JSON.parse(data.textContent);
  if (!segments.length) return;

  // Keep the projected route together if it crosses the antimeridian.
  const referenceLongitude = segments[0][0][1];
  const route = segments.map((segment) => {
    let previousLongitude = referenceLongitude;
    return segment.map(([latitude, longitude, index, instant]) => {
      const adjusted = longitude + 360 * Math.round((previousLongitude - longitude) / 360);
      previousLongitude = adjusted;
      return { position: [latitude, adjusted], index, instant };
    });
  });

  const map = L.map(container, {
    minZoom: 0,
    maxZoom: 19,
    scrollWheelZoom: true,
    preferCanvas: true,
  });
  map.attributionControl.setPrefix(false);
  const routeLayer = L.layerGroup().addTo(map);
  const legend = document.getElementById("track-map-legend");
  const drawSegments = (parts, color, dashArray) => {
    const lines = parts.filter((segment) => segment.length > 1);
    L.polyline(lines, { color: "#ffffff", weight: 8, interactive: false }).addTo(routeLayer);
    L.polyline(lines, { color, weight: 4, dashArray, interactive: false }).addTo(routeLayer);
    parts.filter((segment) => segment.length === 1).forEach(([point]) => {
      L.circleMarker(point, {
        color: "#ffffff", weight: 2, fillColor: color, fillOpacity: 1, radius: 5, interactive: false,
      }).addTo(routeLayer);
    });
  };
  const drawRoute = (endIndex) => {
    const included = [];
    const excluded = [];
    let endpoint = null;
    for (const segment of route) {
      const cut = endIndex === null ? -1 : segment.findIndex((point) => point.index > endIndex);
      const positions = segment.map((point) => point.position);
      if (cut !== -1) excluded.push(positions.slice(Math.max(0, cut - 1)));
      const kept = cut === -1 ? positions : positions.slice(0, cut);
      if (kept.length) {
        included.push(kept);
        endpoint = kept[kept.length - 1];
      }
    }
    routeLayer.clearLayers();
    drawSegments(excluded, "#515861", "6 7");
    drawSegments(included, "#15634d");
    if (endIndex !== null && endpoint) {
      L.circleMarker(endpoint, {
        color: "#ffffff", weight: 3, fillColor: "#15634d", fillOpacity: 1, radius: 8, interactive: false,
      }).addTo(routeLayer);
    }
    legend.hidden = !excluded.length;
  };
  const savedEnd = editor?.endIndex ?? null;
  const points = route.flat();
  let editing = false;
  const fitRoute = () => {
    const visible = points.filter((point) => savedEnd === null || editing || point.index <= savedEnd);
    const bounds = L.latLngBounds(visible.map((point) => point.position));
    map.fitBounds(bounds, { padding: [25, 25], maxZoom: 16 });
  };
  drawRoute(savedEnd);
  fitRoute();
  L.control.scale({ imperial: false }).addTo(map);

  const reset = document.getElementById("track-map-reset");
  const toggle = document.getElementById("track-map-tiles");
  const status = document.getElementById("track-map-status");
  window.enableOptionalMapBackground(map, toggle, status);
  reset.addEventListener("click", fitRoute);
  reset.hidden = false;
  if (!editor) return;

  const selectable = points.filter(({ index }) => index >= editor.firstSelectable && index <= editor.lastSelectable);
  const select = document.getElementById("track-map-select");
  const form = document.getElementById("track-map-end-form");
  const value = document.getElementById("track-map-end-index");
  const selection = document.getElementById("track-map-selection");
  const save = document.getElementById("track-map-save");
  const previous = document.getElementById("track-map-prev");
  const next = document.getElementById("track-map-next");
  const formatTime = new Intl.DateTimeFormat("de-DE", {
    timeZone: editor.timezone, dateStyle: "medium", timeStyle: "medium",
  });
  const instructions = selection.textContent;
  let selected = -1;

  const choosePoint = (offset, pan = false) => {
    const point = selectable[offset];
    selected = offset;
    value.value = point.index;
    const time = point.instant ? formatTime.format(new Date(point.instant)) : "Zeit unbekannt";
    selection.textContent = `GPS-Punkt ${point.index} · ${time}`;
    save.disabled = false;
    previous.disabled = offset === 0;
    next.disabled = offset === selectable.length - 1;
    drawRoute(point.index);
    if (pan) map.panTo(point.position, { animate: false });
  };

  select.addEventListener("click", () => {
    editing = !editing;
    select.setAttribute("aria-pressed", String(editing));
    container.classList.toggle("track-map-selecting", editing);
    form.hidden = !editing;
    if (editing) {
      fitRoute();
    } else {
      selected = -1;
      value.value = "";
      selection.textContent = instructions;
      save.disabled = true;
      previous.disabled = next.disabled = false;
      drawRoute(savedEnd);
    }
  });
  previous.addEventListener("click", () => choosePoint(selected < 0 ? selectable.length - 1 : selected - 1, true));
  next.addEventListener("click", () => choosePoint(selected + 1, true));
  map.on("click", ({ containerPoint }) => {
    if (!editing) return;
    let best = -1;
    let nearest = 24;
    selectable.forEach(({ position }, offset) => {
      const distance = map.latLngToContainerPoint(position).distanceTo(containerPoint);
      if (distance < nearest) {
        nearest = distance;
        best = offset;
      }
    });
    if (best !== -1) choosePoint(best);
  });
  select.hidden = false;
})();
