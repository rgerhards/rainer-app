(() => {
  const panel = document.getElementById("vacation-create-map-tools");
  if (!panel || !window.L || !window.enableOptionalMapBackground) return;

  const form = document.getElementById("vacation-create-form");
  const latitude = form.elements.namedItem("latitude");
  const longitude = form.elements.namedItem("longitude");
  const clear = document.getElementById("vacation-create-map-clear");
  const status = document.getElementById("vacation-create-point-status");
  const pointFromFields = () => {
    if (!latitude.value || !longitude.value || !latitude.validity.valid || !longitude.validity.valid) return null;
    return L.latLng(latitude.valueAsNumber, longitude.valueAsNumber);
  };
  const initialPoint = pointFromFields();
  panel.hidden = false;
  const map = L.map("vacation-create-map", {
    minZoom: 0,
    maxZoom: 19,
    scrollWheelZoom: true,
  }).setView(initialPoint || [51, 10], initialPoint ? 13 : 5);
  map.attributionControl.setPrefix(false);
  L.control.scale({imperial: false}).addTo(map);
  const marker = L.marker(initialPoint || [0, 0], {
    draggable: true, autoPan: true, alt: "Markierung verschieben",
  });

  let dragging = false;
  marker.on("dragstart", () => { dragging = true; });
  const showPoint = () => {
    const point = pointFromFields();
    clear.disabled = !latitude.value && !longitude.value;
    if (point) {
      // Draw the marker in the visible copy of the map near the date line.
      point.lng += 360 * Math.round((map.getCenter().lng - point.lng) / 360);
      if (!dragging) marker.setLatLng(point).addTo(map);
    } else {
      marker.remove();
    }
  };
  const choosePoint = (point) => {
    const wrapped = point.wrap();
    latitude.value = wrapped.lat.toFixed(6);
    longitude.value = wrapped.lng.toFixed(6);
    showPoint();
    status.textContent = `${panel.dataset.pointLabel || "Reiseort"} markiert.`;
  };

  window.enableVacationPlaceSearch?.(panel.querySelector("[data-vacation-place-search]"), (point) => {
    map.setView(point, 13);
    choosePoint(point);
  });
  marker.on("dragend", () => { dragging = false; choosePoint(marker.getLatLng()); });
  map.on("click", ({latlng}) => choosePoint(latlng));
  map.on("moveend", showPoint);
  document.getElementById("vacation-create-map-center").addEventListener("click", () => choosePoint(map.getCenter()));
  clear.addEventListener("click", () => {
    latitude.value = "";
    longitude.value = "";
    showPoint();
    status.textContent = "Markierung gelöscht.";
    latitude.focus();
  });
  [latitude, longitude].forEach((input) => input.addEventListener("input", () => {
    status.textContent = "";
    showPoint();
  }));
  showPoint();

  window.enableOptionalMapBackground(
    map, document.getElementById("vacation-create-map-tiles"), document.getElementById("vacation-create-map-status"),
  );
})();
