(() => {
  const container = document.getElementById("track-map");
  const data = document.getElementById("track-geometry");
  if (!container || !data || !window.L) return;

  const segments = JSON.parse(data.textContent);
  if (!segments.length) return;

  // Keep the projected route together if it crosses the antimeridian.
  const referenceLongitude = segments[0][0][1];
  const route = segments.map((segment) => {
    let previousLongitude = referenceLongitude;
    return segment.map(([latitude, longitude]) => {
      const adjusted = longitude + 360 * Math.round((previousLongitude - longitude) / 360);
      previousLongitude = adjusted;
      return [latitude, adjusted];
    });
  });

  const map = L.map(container, {
    minZoom: 0,
    maxZoom: 19,
    scrollWheelZoom: false,
    preferCanvas: true,
  });
  map.attributionControl.setPrefix(false);
  const routeStyle = { color: "#15634d", weight: 4, interactive: false };
  const lines = route.filter((segment) => segment.length > 1);
  L.polyline(lines, { ...routeStyle, color: "#ffffff", weight: 8 }).addTo(map);
  L.polyline(lines, routeStyle).addTo(map);
  route.filter((segment) => segment.length === 1).forEach(([point]) => {
    L.circleMarker(point, {
      color: "#ffffff", weight: 2, fillColor: routeStyle.color, fillOpacity: 1, radius: 5, interactive: false,
    }).addTo(map);
  });

  const bounds = L.latLngBounds([]);
  route.forEach((segment) => segment.forEach((point) => bounds.extend(point)));
  const fitRoute = () => map.fitBounds(bounds, { padding: [25, 25], maxZoom: 16 });
  fitRoute();
  L.control.scale({ imperial: false }).addTo(map);

  const reset = document.getElementById("track-map-reset");
  const toggle = document.getElementById("track-map-tiles");
  const status = document.getElementById("track-map-status");
  let tiles = null;
  const removeBackground = () => {
    if (tiles) {
      tiles.remove();
      tiles = null;
    }
    toggle.setAttribute("aria-pressed", "false");
    status.hidden = true;
  };
  toggle.addEventListener("click", () => {
    if (tiles) {
      removeBackground();
      return;
    }
    tiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-Mitwirkende',
      maxZoom: 19,
    });
    tiles.on("tileerror", () => {
      status.textContent = "Ein Teil des Kartenhintergrunds konnte nicht geladen werden.";
      status.hidden = false;
    });
    tiles.addTo(map);
    toggle.setAttribute("aria-pressed", "true");
  });

  window.addEventListener("pagehide", removeBackground);
  reset.addEventListener("click", fitRoute);
  reset.hidden = false;
  toggle.hidden = false;
})();
