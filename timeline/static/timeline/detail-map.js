(() => {
  const container = document.getElementById("timeline-map");
  const data = document.getElementById("timeline-map-points");
  if (!container || !data || !window.L) return;

  const rawSegments = JSON.parse(data.textContent);
  if (!rawSegments.length) return;

  const referenceLongitude = rawSegments[0][0][1];
  const segments = rawSegments.map((segment) => {
    let previousLongitude = referenceLongitude;
    return segment.map(([latitude, longitude]) => {
      const wrapped = longitude + 360 * Math.round((previousLongitude - longitude) / 360);
      previousLongitude = wrapped;
      return [latitude, wrapped];
    });
  });
  const map = L.map(container, {minZoom: 0, maxZoom: 19, scrollWheelZoom: false, preferCanvas: true});
  map.attributionControl.setPrefix(false);
  const bounds = L.latLngBounds(segments.flat());
  const fitPoints = () => map.fitBounds(bounds, {padding: [24, 24], maxZoom: 16});
  fitPoints();
  const sourceData = document.getElementById("timeline-map-sources");
  const sources = sourceData ? JSON.parse(sourceData.textContent) : [{segments: segments.length}];
  const styles = {
    tracks: {color: "#12735b"},
    health: {color: "#7145a0", dashArray: "7 7"},
  };
  let offset = 0;
  sources.forEach((source) => {
    const style = styles[source.key] ?? {color: "#235ba8"};
    const group = segments.slice(offset, offset + source.segments);
    offset += source.segments;
    const lines = group.filter((segment) => segment.length > 1);
    if (lines.length) {
      L.polyline(lines, {color: "#ffffff", weight: 8, interactive: false}).addTo(map);
      L.polyline(lines, {...style, weight: 4, interactive: false}).addTo(map);
    }
    group.filter((segment) => segment.length === 1).forEach(([point]) => {
      L.circleMarker(point, {
        color: "#ffffff", fillColor: style.color, fillOpacity: 1, weight: 2, radius: 7,
      }).addTo(map);
    });
  });

  L.control.scale({imperial: false}).addTo(map);
  const reset = document.getElementById("timeline-map-reset");
  reset.addEventListener("click", fitPoints);
  reset.hidden = false;
  const toggle = document.getElementById("timeline-map-tiles");
  if (toggle.hasAttribute("data-remember-background")) {
    const preference = "timeline-day-background";
    try {
      toggle.checked = sessionStorage.getItem(preference) !== "off";
      toggle.addEventListener("change", () => {
        try {
          sessionStorage.setItem(preference, toggle.checked ? "on" : "off");
        } catch {
          // The switch works on this page even when storage is disabled.
        }
      });
    } catch {
      // Use the initial checkbox state when storage is disabled.
    }
  }
  window.enableOptionalMapBackground(map, toggle, document.getElementById("timeline-map-status"));
})();
