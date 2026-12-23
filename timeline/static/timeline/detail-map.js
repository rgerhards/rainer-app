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
  const map = L.map(container, {minZoom: 0, maxZoom: 19, scrollWheelZoom: true, preferCanvas: true});
  map.attributionControl.setPrefix(false);
  const bounds = L.latLngBounds(segments.flat());
  const fitPoints = () => map.fitBounds(bounds, {padding: [24, 24], maxZoom: 16});
  fitPoints();
  const sourceData = document.getElementById("timeline-map-sources");
  const sources = sourceData ? JSON.parse(sourceData.textContent) : [{segments: segments.length}];
  const styles = {
    tracks: {color: "#12735b"},
    health: {color: "#7145a0", dashArray: "7 7"},
    diary: {color: "#b64c19", dashArray: "2 6"},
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
    if (source.key === "diary") {
      group.forEach((segment, segmentIndex) => segment.forEach((point, pointIndex) => {
        const sample = source.points[segmentIndex][pointIndex];
        const radius = L.circle(point, {
          radius: sample.accuracy, color: style.color, fillOpacity: 0.12, interactive: false,
        });
        L.circleMarker(point, {
          color: "#ffffff", fillColor: style.color, fillOpacity: 1, weight: 1, radius: 5,
        }).bindPopup(`${sample.time} · Genauigkeit ca. ${Math.round(sample.accuracy)} m`)
          .on("popupopen", () => radius.addTo(map).bringToBack())
          .on("popupclose", () => radius.remove())
          .addTo(map);
      }));
      source.stays.forEach((stay) => {
        const [latitude, longitude] = stay.coordinates;
        const wrappedLongitude = longitude + 360 * Math.round((referenceLongitude - longitude) / 360);
        L.circleMarker([latitude, wrappedLongitude], {
          color: style.color, fill: false, weight: 3, radius: 10, interactive: false,
        }).addTo(map);
      });
      return;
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
  window.enableOptionalMapBackground(map, toggle, document.getElementById("timeline-map-status"));
})();
