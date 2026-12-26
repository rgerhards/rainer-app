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
    const referenceLongitude = places[0]?.point[1] ?? timeline[0]?.segments[0]?.[0]?.[1] ?? 0;
    const projectPoint = ([latitude, longitude], adjacentLongitude = referenceLongitude) => {
      const adjusted = longitude + 360 * Math.round((adjacentLongitude - longitude) / 360);
      return [latitude, adjusted];
    };
    const projectLine = (segment, adjacentLongitude = referenceLongitude) => segment.map((coordinate) => {
      const point = projectPoint(coordinate, adjacentLongitude);
      adjacentLongitude = point[1];
      return point;
    });
    const timelineLayer = L.featureGroup();
    const placesLayer = L.featureGroup();
    const timelineColors = {visit: "#734493", activity: "#4b5368", timelinePath: "#235ba8"};
    const makeLink = (url, text) => {
      const link = document.createElement("a");
      link.href = url;
      link.textContent = text;
      return link;
    };
    function addTimeline(layer, entries) {
      for (const {kind, label, url, segments} of entries) {
        const color = timelineColors[kind];
        for (const segment of segments) {
          if (!segment.length) continue;
          const points = projectLine(segment);
          const feature = points.length > 1
            ? L.polyline(points, {color, weight: 4, opacity: 0.8})
            : L.circleMarker(points[0], {color, radius: 5, fillOpacity: 0.8});
          feature.bindPopup(makeLink(url, `${label} · Zeitachse`)).addTo(layer);
        }
      }
    }

    addTimeline(timelineLayer, timeline);

    places.forEach(({label, point: coordinate, inferred, base, hotel}) => {
      const point = projectPoint(coordinate);
      const marker = L.circleMarker(point, {
        radius: base || hotel ? 12 : 8,
        color: base || hotel ? "#59377c" : inferred ? "#704a23" : "#155741",
        fill: !base && !hotel,
        fillColor: inferred ? "#f7d8a1" : "#2b9d77",
        fillOpacity: 0.95,
        dashArray: inferred ? "3 2" : null,
      }).addTo(placesLayer);
      const popup = document.createElement("span");
      popup.textContent = inferred ? `${label} (ungefähr)` : label;
      marker.bindPopup(popup);
    });
    const flightsLayer = L.featureGroup();
    const reset = document.getElementById("vacation-map-reset");
    let fitWhenShown = false;
    const fitPlaces = () => {
      const bounds = L.latLngBounds([]);
      const visibleLayers = [placesLayer, timelineLayer];
      if (map.hasLayer(flightsLayer)) visibleLayers.push(flightsLayer);
      for (const layer of visibleLayers) {
        const geometry = layer.getBounds();
        if (geometry.isValid()) bounds.extend(geometry);
      }
      reset.hidden = !bounds.isValid();
      if (panel?.hidden) {
        fitWhenShown = true;
        return;
      }
      if (bounds.isValid()) {
        map.fitBounds(bounds, {padding: [28, 28], maxZoom: 13});
      } else {
        map.setView([20, 0], 2);
      }
    };
    fitPlaces();
    panel?.addEventListener("vacation:panel-shown", () => {
      if (!fitWhenShown) return;
      fitWhenShown = false;
      map.invalidateSize();
      fitPlaces();
    });
    // Leaflet initializes its renderer bounds with the first view.
    const timelineControl = L.control.layers({}, {"Google-Maps-Zeitachse": timelineLayer}, {collapsed: false});
    let timelineWasAdded = false;
    function updateTimelineControl() {
      if (!timelineLayer.getBounds().isValid()) {
        timelineControl.remove();
      } else {
        if (!timelineWasAdded) {
          timelineLayer.addTo(map);
          timelineWasAdded = true;
        }
        timelineControl.addTo(map);
      }
    }
    updateTimelineControl();
    placesLayer.addTo(map);
    L.control.scale({imperial: false}).addTo(map);
    reset.addEventListener("click", fitPlaces);

    const journeyButton = document.getElementById("vacation-map-journey");
    if (journeyButton) {
      const journeyTimeline = L.featureGroup();
      const journeyStatus = document.getElementById("vacation-map-journey-status");
      const flightLegend = document.getElementById("vacation-journey-flights");
      const gapLegend = document.getElementById("vacation-journey-flight-gaps");
      const flightLinks = document.getElementById("vacation-journey-flight-links");
      const journeyLimited = document.getElementById("vacation-journey-limited");
      const journeyBoundary = document.getElementById("vacation-journey-boundary");
      const stayNotes = panel.querySelectorAll("[data-vacation-stay-note]");
      let payload = null;
      let request = null;
      let requested = false;

      function prepareJourney(data) {
        const extraFlights = L.featureGroup();
        const links = document.createDocumentFragment();
        let hasGaps = false;
        for (const {label: flight, direction, url, segments, gaps} of data.flights) {
          const outbound = direction === "outbound";
          const inbound = direction === "return";
          const label = outbound ? `Hinflug · ${flight}` : inbound ? `Rückflug · ${flight}` : flight;
          // Draw the wider outbound track first so coincident routes stay visible.
          const color = inbound ? "#ef7200" : "#006a80";
          const weight = outbound ? 9 : inbound ? 4 : 5;
          const positionByCoordinate = new Map();
          let previousLongitude = referenceLongitude;
          const paths = segments.filter((segment) => segment.length).map((segment) => {
            const points = projectLine(segment, previousLongitude);
            previousLongitude = points.at(-1)[1];
            segment.forEach((point, index) => positionByCoordinate.set(point.join(","), points[index]));
            return points;
          });
          for (const [from, to] of gaps) {
            const start = positionByCoordinate.get(from.join(",")) ?? projectPoint(from);
            const end = projectPoint(to, start[1]);
            L.polyline([start, end], {color, weight, dashArray: "12 8"})
              .bindPopup(makeLink(url, `${label} · Geschätzte Verbindung`)).addTo(extraFlights);
            hasGaps = true;
          }
          for (const points of paths) {
            const feature = points.length > 1
              ? L.polyline(points, {color, weight})
              : L.circleMarker(points[0], {color, radius: outbound ? 9 : 5, fillOpacity: 0.9});
            feature.bindPopup(makeLink(url, `${label} · Zeitachse`)).addTo(extraFlights);
          }
          if (paths.length || gaps.length) {
            const row = document.createElement("li");
            const link = makeLink(url, label);
            link.className = "vacation-journey-flight-line";
            link.style.setProperty("--flight-color", color);
            row.append(link);
            links.append(row);
          }
        }
        const extraTimeline = L.featureGroup();
        addTimeline(extraTimeline, data.timeline);
        flightsLayer.addLayer(extraFlights);
        journeyTimeline.addLayer(extraTimeline);
        flightLinks.replaceChildren(links);
        return {
          hasGaps, hasFlights: extraFlights.getBounds().isValid(),
          limited: data.limited, boundaryPaths: data.boundary_paths,
        };
      }

      function setJourney(active) {
        journeyButton.setAttribute("aria-pressed", String(active));
        if (active) {
          timelineLayer.addLayer(journeyTimeline);
          if (payload.hasFlights) flightsLayer.addTo(map);
        } else {
          timelineLayer.removeLayer(journeyTimeline);
          flightsLayer.remove();
        }
        flightLegend.hidden = !(active && payload.hasFlights);
        gapLegend.hidden = !(active && payload.hasGaps);
        journeyLimited.hidden = !(active && payload.limited);
        journeyBoundary.hidden = !(active && payload.boundaryPaths);
        const empty = document.getElementById("vacation-map-empty");
        if (empty) empty.hidden = active && (journeyTimeline.getBounds().isValid() || payload.hasFlights);
        for (const note of stayNotes) note.hidden = active;
        updateTimelineControl();
        placesLayer.bringToFront();
        fitPlaces();
      }

      function showJourney() {
        setJourney(true);
        journeyStatus.textContent = journeyTimeline.getBounds().isValid() || payload.hasFlights
          ? "An- und Abreise eingeblendet."
          : "Für diese Reise liegen keine weiteren Reisewege vor.";
      }

      journeyButton.hidden = false;
      journeyButton.addEventListener("click", () => {
        requested = !requested;
        if (!requested) {
          if (payload) setJourney(false);
          journeyButton.setAttribute("aria-pressed", "false");
          journeyStatus.textContent = "";
          return;
        }
        if (payload) {
          showJourney();
          return;
        }
        journeyButton.setAttribute("aria-pressed", "true");
        journeyStatus.textContent = "An- und Abreise wird geladen …";
        if (request) return;
        request = fetch(journeyButton.dataset.url, {headers: {Accept: "application/json"}})
          .then((response) => {
            if (!response.ok) throw new Error("Journey request failed");
            return response.json();
          }).then((data) => {
            payload = prepareJourney(data);
            if (requested) showJourney();
          }).catch(() => {
            if (!requested) return;
            requested = false;
            if (payload) setJourney(false);
            journeyButton.setAttribute("aria-pressed", "false");
            journeyStatus.textContent = "An- und Abreise konnte nicht geladen werden. Erneut versuchen.";
          }).finally(() => { request = null; });
      });
    }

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

    let stopChosen = false;
    const selectedStop = L.circleMarker([0, 0], {
      color: "#155741", fillColor: "#2b9d77", fillOpacity: 0.95,
      radius: 8, interactive: false,
    });
    const chooseStop = (point) => {
      const wrapped = point.wrap();
      stopChosen = true;
      selectedStop.setLatLng(point).addTo(map);
      latitude.value = wrapped.lat.toFixed(6);
      longitude.value = wrapped.lng.toFixed(6);
      setPicking(false);
      const fields = stopForm.closest("details");
      fields.open = true;
    };

    const hotel = document.getElementById("hotel-form");
    const hotelPick = document.getElementById("hotel-pick");
    const selection = hotel.elements.accommodation_id;
    const save = hotel.querySelector('[type="submit"]');
    const position = document.getElementById("hotel-position");
    const pin = L.marker([0, 0], {draggable: true, alt: "Hotel verschieben", autoPan: true});
    function markHotel(point) {
      const wrapped = point?.wrap();
      hotel.elements.latitude.value = wrapped ? wrapped.lat.toFixed(6) : "";
      hotel.elements.longitude.value = wrapped ? wrapped.lng.toFixed(6) : "";
      if (point) pin.setLatLng(point).addTo(map);
      else pin.remove();
      save.disabled = !point || Boolean(selection && !selection.value);
      position.textContent = point
        ? "Markierung · " + hotel.elements.latitude.value + "°, " + hotel.elements.longitude.value + "°"
        : "Noch keine Markierung gewählt.";
    }
    function loadHotel() {
      const saved = selection?.selectedOptions[0]?.dataset;
      const point = saved?.lat ? L.latLng(Number(saved.lat), Number(saved.lng)) : null;
      markHotel(point);
      if (point) map.setView(point, 17);
    }
    function editHotel(open) {
      setPicking(false);
      hotel.hidden = !open;
      hotelPick.textContent = open ? "Hotelmarkierung schließen" : "Hotel markieren";
      hotelPick.setAttribute("aria-expanded", String(open));
      container.classList.toggle("vacation-map-picking", open);
      if (open) {
        selectedStop.remove();
        loadHotel();
      } else {
        pin.remove();
        if (stopChosen) selectedStop.addTo(map);
      }
    }
    document.getElementById("hotel-tools").hidden = false;
    hotelPick.addEventListener("click", () => editHotel(hotel.hidden));
    selection?.addEventListener("change", loadHotel);
    pin.on("dragend", () => markHotel(pin.getLatLng()));
    document.getElementById("hotel-center").addEventListener("click", () => markHotel(map.getCenter()));
    document.getElementById("hotel-cancel").addEventListener("click", () => {
      editHotel(false);
      hotelPick.focus();
    });
    if (hotel.querySelector('[role="alert"]')) {
      const lat = hotel.elements.latitude.value;
      const lng = hotel.elements.longitude.value;
      editHotel(true);
      if (lat && lng && Math.abs(Number(lat)) <= 90 && Math.abs(Number(lng)) <= 180) {
        const point = L.latLng(Number(lat), Number(lng));
        markHotel(point);
        map.setView(point, 17);
      }
    }

    [latitude, longitude].forEach((input) => input.addEventListener("input", () => { stopChosen = false; selectedStop.remove(); }));
    window.enableVacationPlaceSearch?.(document.querySelector("[data-vacation-place-search]"), (point) => {
      map.setView(point, hotel.hidden ? 13 : 17);
      if (!hotel.hidden) return;
      chooseStop(point);
    });
    pick.hidden = false;
    pick.addEventListener("click", () => {
      if (!hotel.hidden) editHotel(false);
      setPicking(pick.getAttribute("aria-pressed") !== "true");
    });
    map.on("click", ({latlng}) => {
      if (!hotel.hidden) { map.closePopup(); markHotel(latlng); return; }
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
