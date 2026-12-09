(() => {
  const container = document.getElementById("vacation-map");
  const data = document.getElementById("vacation-map-places");
  if (!container || !data || !window.L) return;

  const places = JSON.parse(data.textContent);
  const timeline = JSON.parse(document.getElementById("vacation-map-timeline").textContent);
  if (!places.length && !timeline.length) return;
  const map = L.map(container, {minZoom: 0, maxZoom: 19, scrollWheelZoom: false});
  map.attributionControl.setPrefix(false);
  const bounds = L.latLngBounds([]);
  const referenceLongitude = places.length ? places[0].point[1] : timeline[0].segments[0][0][1];
  const projectPoint = ([latitude, longitude], adjacentLongitude = referenceLongitude) => {
    const adjusted = longitude + 360 * Math.round((adjacentLongitude - longitude) / 360);
    const point = [latitude, adjusted];
    bounds.extend(point);
    return point;
  };
  const timelineLayer = L.featureGroup();
  const placesLayer = L.featureGroup();
  const timelineColors = {visit: "#734493", activity: "#4b5368", timelinePath: "#235ba8"};
  timeline.forEach(({kind, label, url, segments}) => {
    const color = timelineColors[kind];
    segments.forEach((segment) => {
      let adjacentLongitude = referenceLongitude;
      const points = segment.map((coordinate) => {
        const point = projectPoint(coordinate, adjacentLongitude);
        adjacentLongitude = point[1];
        return point;
      });
      const feature = points.length > 1
        ? L.polyline(points, {color, weight: 4, opacity: 0.8})
        : L.circleMarker(points[0], {color, radius: 5, fillOpacity: 0.8});
      const link = document.createElement("a");
      link.href = url;
      link.textContent = `${label} · Zeitachse`;
      feature.bindPopup(link).addTo(timelineLayer);
    });
  });

  places.forEach(({label, point: coordinate, inferred}) => {
    const point = projectPoint(coordinate);
    const marker = L.circleMarker(point, {
      radius: 8,
      color: inferred ? "#704a23" : "#155741",
      fillColor: inferred ? "#f7d8a1" : "#2b9d77",
      fillOpacity: 0.95,
      dashArray: inferred ? "3 2" : null,
    }).addTo(placesLayer);
    const popup = document.createElement("span");
    popup.textContent = inferred ? `${label} (ungefähr)` : label;
    marker.bindPopup(popup);
  });
  const fitPlaces = () => map.fitBounds(bounds, {padding: [28, 28], maxZoom: 13});
  fitPlaces();
  // Leaflet initializes its renderer bounds with the first view.
  if (timeline.length) {
    timelineLayer.addTo(map);
    L.control.layers({}, {"Google-Maps-Zeitachse": timelineLayer}, {collapsed: false}).addTo(map);
  }
  placesLayer.addTo(map);
  L.control.scale({imperial: false}).addTo(map);
  const reset = document.getElementById("vacation-map-reset");
  reset.addEventListener("click", fitPlaces);
  reset.hidden = false;
  window.enableOptionalMapBackground(
    map, document.getElementById("vacation-map-tiles"), document.getElementById("vacation-map-status"),
  );
})();
