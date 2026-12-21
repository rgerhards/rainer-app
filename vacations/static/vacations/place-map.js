(() => {
  const container = document.getElementById("vacation-map");
  const data = document.getElementById("vacation-map-places");
  if (!container || !data || !window.L) return;

  const panel = container.closest(".vacation-trip-panel");
  if (panel?.hidden) {
    panel.addEventListener("vacation:panel-shown", initializeMap, {once: true});
  } else {
    initializeMap();
  }

  function initializeMap() {
    container.hidden = false;
    const places = JSON.parse(data.textContent);
    const timeline = JSON.parse(document.getElementById("vacation-map-timeline").textContent);
    const map = L.map(container, {minZoom: 0, maxZoom: 19, scrollWheelZoom: true});
    map.attributionControl.setPrefix(false);
    const bounds = L.latLngBounds([]);
    const referenceLongitude = places[0]?.point[1] ?? timeline[0]?.segments[0]?.[0]?.[1] ?? 0;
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

    places.forEach(({label, point: coordinate, inferred, base}) => {
      const point = projectPoint(coordinate);
      const marker = L.circleMarker(point, {
        radius: base ? 12 : 8,
        color: base ? "#59377c" : inferred ? "#704a23" : "#155741",
        fill: !base,
        fillColor: inferred ? "#f7d8a1" : "#2b9d77",
        fillOpacity: 0.95,
        dashArray: inferred ? "3 2" : null,
      }).addTo(placesLayer);
      const popup = document.createElement("span");
      popup.textContent = inferred ? `${label} (ungefähr)` : label;
      marker.bindPopup(popup);
    });
    const fitPlaces = () => {
      if (bounds.isValid()) {
        map.fitBounds(bounds, {padding: [28, 28], maxZoom: 13});
      } else {
        map.setView([20, 0], 2);
      }
    };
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
    reset.hidden = !bounds.isValid();

    const pick = document.getElementById("vacation-map-pick");
    const pickStatus = document.getElementById("vacation-map-pick-status");
    const stopForm = document.getElementById("vacation-stop-form");
    const latitude = stopForm.elements.namedItem("latitude");
    const longitude = stopForm.elements.namedItem("longitude");

    const setPicking = (active) => {
      pick.setAttribute("aria-pressed", String(active));
      container.classList.toggle("vacation-map-picking", active);
      pickStatus.hidden = !active;
      pickStatus.textContent = active ? "Wähle die Position mit einem Klick auf die Karte." : "";
    };

    const selectedStop = L.circleMarker([0, 0], {
      color: "#155741", fillColor: "#2b9d77", fillOpacity: 0.95,
      radius: 8, interactive: false,
    });
    const chooseStop = (point) => {
      const wrapped = point.wrap();
      selectedStop.setLatLng(point).addTo(map);
      latitude.value = wrapped.lat.toFixed(6);
      longitude.value = wrapped.lng.toFixed(6);
      setPicking(false);
      const fields = stopForm.closest("details");
      fields.open = true;
    };

    [latitude, longitude].forEach((input) => input.addEventListener("input", () => selectedStop.remove()));
    window.enableVacationPlaceSearch?.(document.querySelector("[data-vacation-place-search]"), (point) => {
      map.setView(point, 13);
      chooseStop(point);
    });
    pick.hidden = false;
    pick.addEventListener("click", () => setPicking(pick.getAttribute("aria-pressed") !== "true"));
    map.on("click", ({latlng}) => {
      if (pick.getAttribute("aria-pressed") !== "true") return;
      chooseStop(latlng);
      const name = stopForm.elements.namedItem("name");
      (name.value ? latitude : name).focus();
    });
    window.enableOptionalMapBackground(
      map, document.getElementById("vacation-map-tiles"), document.getElementById("vacation-map-status"),
    );

    // Leaflet needs a fresh size after a tab switch or viewport change.
    const resize = new ResizeObserver(() => {
      if (container.clientWidth) map.invalidateSize();
    });
    resize.observe(container);
  }
})();
