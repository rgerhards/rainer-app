(() => {
  if (!window.L || !window.enableOptionalMapBackground) return;

  function drawRoute(container, source) {
    const origin = source[0][0][1];
    const segments = source.map((segment) => {
      let previousLongitude = origin;
      return segment.map(([latitude, longitude]) => {
        const wrapped = longitude + 360 * Math.round((previousLongitude - longitude) / 360);
        previousLongitude = wrapped;
        return [latitude, wrapped];
      });
    });
    const map = L.map(container, {minZoom: 0, maxZoom: 19, scrollWheelZoom: false, preferCanvas: true});
    map.attributionControl.setPrefix(false);
    const bounds = L.latLngBounds(segments.flat());
    const fitRoute = () => map.fitBounds(bounds, {padding: [24, 24], maxZoom: 16});
    fitRoute();
    const color = "#17685d";
    const lines = segments.filter((segment) => segment.length > 1);
    if (lines.length) {
      L.polyline(lines, {color: "#ffffff", weight: 8, interactive: false}).addTo(map);
      L.polyline(lines, {color, weight: 4, interactive: false}).addTo(map);
    }
    function marker(position, fillColor, radius) {
      L.circleMarker(position, {
        color: "#ffffff", fillColor, fillOpacity: 1, weight: 2, radius, interactive: false,
      }).addTo(map);
    }
    segments.filter((segment) => segment.length === 1).forEach(([point]) => marker(point, color, 4));
    marker(segments[0][0], color, 8);
    if (segments.length > 1 || segments[0].length > 1) marker(segments.at(-1).at(-1), "#bd5428", 6);
    L.control.scale({imperial: false}).addTo(map);
    return {map, fitRoute};
  }

  document.querySelectorAll("details[data-training-route]").forEach((details) => {
    const container = details.querySelector("[data-training-map]");
    const status = details.querySelector("[data-training-map-status]");
    let geometryRequest;
    let route;

    async function showMap() {
      if (!details.open) return;
      if (route) {
        route.map.invalidateSize();
        return;
      }
      status.textContent = "Strecke wird geladen …";
      status.hidden = false;
      geometryRequest ??= fetch(details.dataset.trainingRoute, {mode: "same-origin", cache: "no-store"})
        .then((response) => {
          if (!response.ok) throw new Error("Route unavailable");
          return response.json();
        });
      try {
        const geometry = await geometryRequest;
        if (!details.open || route) return;
        container.hidden = false;
        route = drawRoute(container, geometry.segments);
        status.hidden = true;
        details.querySelector("[data-training-map-sampled]").hidden = !geometry.sampled;
        details.querySelector("[data-training-map-actions]").hidden = false;
        details.querySelector("[data-training-map-privacy]").hidden = false;
        details.querySelector("[data-training-map-reset]").addEventListener("click", route.fitRoute);
        window.enableOptionalMapBackground(
          route.map, details.querySelector("[data-training-map-tiles]"), details.querySelector("[data-training-map-tile-status]"),
        );
      } catch {
        geometryRequest = undefined;
        container.hidden = true;
        status.textContent = "Die Streckenkarte konnte nicht geladen werden.";
      }
    }

    details.addEventListener("toggle", showMap);
    showMap();
  });
})();
