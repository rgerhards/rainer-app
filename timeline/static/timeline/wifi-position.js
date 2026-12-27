(() => {
  const get = id => document.getElementById(id);
  const lat = get("id_lat");
  const lon = get("id_lon");
  const radius = get("id_radius");
  const steps = document.querySelectorAll(".wifi-steps button");
  const show = get("wifi-show");
  let map, marker, circle;

  function position() {
    const values = [lat, lon].map(field => parseCoordinate(field.value));
    if (Math.abs(values[0]) <= 90 && Math.abs(values[1]) <= 180) return values;
  }

  function parseCoordinate(value) {
    return value.trim() ? Number(value.replace(",", ".")) : NaN;
  }

  function refresh(center = false) {
    const point = position();
    steps.forEach(button => { button.disabled = !point; });
    if (!map) return;
    if (!point) {
      marker.remove();
      circle.remove();
      return;
    }
    marker.setLatLng(point).addTo(map);
    if (radius.value && radius.validity.valid) {
      circle.setLatLng(point).setRadius(radius.valueAsNumber).addTo(map);
    } else {
      circle.remove();
    }
    if (center) map.setView(point, Math.max(18, map.getZoom()), {animate: false});
    else map.panInside(point, {padding: [28, 44], animate: false});
  }

  function setPoint(point) {
    lat.value = point.lat.toFixed(7);
    lon.value = point.wrap().lng.toFixed(7);
    refresh();
  }

  show.addEventListener("click", () => {
    show.hidden = true;
    get("wifi-picker").hidden = false;
    const point = position();
    map = L.map("wifi-map", {maxZoom: 19, minZoom: 3});
    map.setView(point || [51.1, 10.1], point ? 18 : 6);
    map.attributionControl.setPrefix(false);
    window.enableOptionalMapBackground(map, get("wifi-tiles"), get("wifi-status"));
    marker = L.marker(map.getCenter(), {draggable: true, alt: "Mittelpunkt"});
    circle = L.circle(map.getCenter(), {interactive: false});
    marker.on("drag", () => circle.setLatLng(marker.getLatLng()));
    marker.on("dragend", () => setPoint(marker.getLatLng()));
    map.on("click", event => setPoint(event.latlng));
    refresh();
    get("wifi-map").focus({preventScroll: true});
  });

  steps.forEach(button => button.addEventListener("click", () => {
    const [y, x] = position();
    const direction = button.dataset.direction;
    const degree = 180 / (Math.PI * 6371000);
    if (direction === "north" || direction === "south") {
      const next = y + (direction === "north" ? degree : -degree);
      if (Math.abs(next) <= 90) lat.value = next.toFixed(7);
    } else if (Math.abs(y) < 90) {
      const delta = degree / Math.cos(y * Math.PI / 180);
      const next = x + (direction === "east" ? delta : -delta);
      lon.value = (next - 360 * Math.floor((next + 180) / 360)).toFixed(7);
    }
    refresh();
  }));

  for (const field of [lat, lon]) field.addEventListener("change", () => refresh(true));
  radius.addEventListener("input", () => refresh());
  refresh();
  get("wifi-position").hidden = false;
})();
