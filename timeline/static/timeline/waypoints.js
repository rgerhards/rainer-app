window.enableTimelineWaypoints = (map, gaps, pathMode, diary) => {
  const form = document.getElementById("timeline-waypoint-editor");
  if (!form) return;
  const intervalList = document.getElementById("diary-interval");
  let selected;

  const container = map.getContainer();
  const status = document.getElementById("timeline-waypoint-status");
  const interval = document.getElementById("timeline-waypoint-interval");
  const title = form.querySelector("[data-waypoint-title]");
  const error = document.getElementById("timeline-waypoint-error");
  const cancel = form.querySelector("[data-waypoint-cancel]");
  const remove = form.querySelector("[data-waypoint-delete]");
  const submit = form.querySelector('button[type="submit"]');
  const lat = form.elements.latitude;
  const lon = form.elements.longitude;
  const lists = new Map(
    Array.from(document.querySelectorAll("[data-waypoint-gap]"), (list) => [Number(list.dataset.waypointGap), list]),
  );
  const savedIcon = L.divIcon({className: "timeline-waypoint-marker", iconSize: [14, 14]});
  const roadStatus = document.getElementById("timeline-road-status");
  let queue = Promise.resolve();
  let active;
  let marker;
  let press;
  let saving = false;

  function unwrap(previousLongitude, longitude) {
    return longitude + 360 * Math.round((previousLongitude - longitude) / 360);
  }

  function geometry(target, points = target.gap.waypoints) {
    const vertices = [target.before];
    for (const {latitude, longitude} of points) {
      vertices.push([latitude, unwrap(vertices.at(-1)[1], longitude)]);
    }
    return [...vertices, [target.after[0], unwrap(vertices.at(-1)[1], target.after[1])]];
  }

  function announce(message) {
    status.hidden = !message;
    status.textContent = message;
  }

  function focusGap(target, id) {
    const list = target.continuous ? (target === selected && intervalList) : lists.get(target.index);
    if (list && (!list.closest("details") || list.closest("details").open)) {
      (list.querySelector(`[data-waypoint-id="${id}"]`) ?? list.querySelector("button"))?.focus();
    } else {
      container.focus();
    }
  }

  function close(restoreFocus = false) {
    if (!active) return;
    const {target, index, id} = active;
    target.line.setLatLngs(geometry(target));
    if (target.continuous && !target.gap.waypoints.length) target.line.remove();
    if (id !== null) target.markers[index].addTo(map);
    marker.remove();
    form.hidden = true;
    if (restoreFocus) focusGap(target, id);
    active = null;
    syncRoadControls(target);
    if (!saving) refreshRoad(target);
  }

  function drawPreview(latitude, longitude) {
    const {target, index, id} = active;
    const points = target.gap.waypoints.slice();
    points.splice(index, id === null ? 0 : 1, {latitude, longitude});
    const vertices = geometry(target, points);
    target.line.setLatLngs(vertices);
    marker.setLatLng(vertices[index + 1]);
  }

  function preview(point) {
    const {lat: latitude, lng: longitude} = point.wrap();
    lat.value = latitude.toFixed(6);
    lon.value = longitude.toFixed(6);
    drawPreview(latitude, longitude);
  }

  function open(target, index, id, point, focus = false) {
    if (saving) return;
    close();
    map.closePopup();
    announce("");
    error.textContent = "";
    const vertices = geometry(target);
    if (target.continuous) {
      target.line.addTo(map);
      map.fitBounds(vertices, {padding: [32, 32], maxZoom: 18, animate: false});
    }
    const initial = point ?? (id === null
      ? map.layerPointToLatLng(map.latLngToLayerPoint(vertices[index])
        .add(map.latLngToLayerPoint(vertices[index + 1])).divideBy(2))
      : L.latLng(vertices[index + 1]));
    active = {target, index, id};
    deactivateRoad(target);
    roadSummary();
    if (id !== null) target.markers[index].remove();
    marker = L.marker(initial, {
      draggable: true, keyboard: false, alt: "Manueller Wegpunkt", zIndexOffset: 500,
    }).addTo(map);
    marker.on("drag", () => preview(marker.getLatLng()));
    title.textContent = id === null ? "Wegpunkt hinzufügen" : "Wegpunkt " + (index + 1) + " bearbeiten";
    interval.textContent = target.gap.start + " – " + target.gap.end;
    remove.hidden = id === null;
    form.hidden = false;
    preview(initial);
    if (focus) lat.focus();
  }

  function action(label, callback) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "button secondary timeline-waypoint-edit";
    button.textContent = label;
    button.addEventListener("click", callback);
    return button;
  }

  function requestData(target) {
    const data = new FormData();
    for (const name of ["day", "csrfmiddlewaretoken"]) data.set(name, form.elements[name].value);
    data.set("before", target.gap.before);
    data.set("after", target.gap.after);
    return data;
  }

  function syncRoadControls(target) {
    for (const button of [target.roadButton, target.popupRoadButton]) {
      if (!button) continue;
      button.textContent = target.roadRequested
        ? "Straßenvorschau ausblenden"
        : "Geschätzten Straßenverlauf zeigen (Autoprofil)";
      button.setAttribute("aria-pressed", String(Boolean(target.roadRequested)));
      button.disabled = active?.target === target;
    }
  }

  function deactivateRoad(target) {
    target.roadRequested?.abort();
    target.roadRequested = null;
    target.line.setStyle({opacity: 0.8});
    target.roadLine?.remove();
    target.roadLine = null;
    target.roadFailed = false;
    syncRoadControls(target);
  }

  function roadSummary() {
    if (!roadStatus) return;
    const pending = gaps.filter(t => t.roadRequested && !t.roadLine).length;
    const failed = gaps.filter(t => t.roadFailed).length;
    roadStatus.hidden = !pending && !failed;
    roadStatus.textContent = [
      pending ? "Straßenverlauf wird berechnet …" : "",
      failed ? "Keine passende Straße für " + failed + " Verbindung(en). Die orange Linie bleibt sichtbar." : "",
    ].filter(Boolean).join(" ");
  }

  function toggleRoad(target) {
    if (saving || active?.target === target) return;
    target.manualRoad = !target.roadRequested;
    if (target.manualRoad && pathMode && !roadsEnabled()) {
      pathMode.value = pathMode.value === "foot" ? "both" : "roads";
      pathMode.dispatchEvent(new Event("change"));
    }
    refreshRoad(target);
  }

  function roadsEnabled() {
    return pathMode?.value === "roads" || pathMode?.value === "both";
  }

  function refreshRoad(target) {
    deactivateRoad(target);
    if (active?.target !== target && roadsEnabled() && target.manualRoad) {
      const request = new AbortController();
      target.roadRequested = request;
      syncRoadControls(target);
      // Serialize local routing work, skipping obsolete edits before sending.
      queue = queue.then(() => loadRoad(target, request));
    }
    roadSummary();
  }

  async function loadRoad(target, request) {
    if (target.roadRequested !== request) return;
    try {
      const response = await fetch(form.dataset.roadUrl, {
        method: "POST", body: requestData(target), headers: {Accept: "application/json"},
        signal: request.signal,
      });
      if (!response.ok || response.redirected) throw new Error();
      const {route} = await response.json();
      if (target.roadRequested !== request) return;
      let longitude = target.before[1];
      const vertices = route.map(([latitude, lng]) => {
        longitude = unwrap(longitude, lng);
        return [latitude, longitude];
      });
      target.roadLine = L.polyline(vertices, {
        color: "#3158ab", weight: 3, dashArray: "2 6", interactive: false, timelinePathKind: "road-preview",
      }).addTo(map);
      target.line.setStyle({opacity: 0.35});
    } catch {
      if (target.roadRequested !== request) return;
      deactivateRoad(target);
      target.roadFailed = true;
    } finally {
      roadSummary();
    }
  }

  function renderSaved(target) {
    const points = target.gap.waypoints;
    const vertices = geometry(target);
    target.line.setLatLngs(vertices);
    target.markers?.forEach((pin) => pin.remove());
    target.markers = points.map(({id}, index) => {
      const label = "Wegpunkt " + (index + 1) + " bearbeiten";
      return L.marker(vertices[index + 1], {icon: savedIcon, title: label, alt: label})
        .on("click", () => open(target, index, id, null, true)).addTo(map);
    });
    if (target.continuous) {
      if (points.length) target.line.addTo(map);
      else target.line.remove();
      if (target === selected) showInterval();
      return;
    }
    const list = lists.get(target.index);
    if (!list) return;
    const add = action("Wegpunkt hinzufügen", () => open(target, points.length, null, null, true));
    list.replaceChildren(add);
    points.forEach(({id}, index) => {
      const edit = action("Wegpunkt " + (index + 1) + " bearbeiten", () => open(target, index, id, null, true));
      edit.dataset.waypointId = id;
      list.append(edit);
    });
    target.roadButton = action("", () => toggleRoad(target));
    syncRoadControls(target);
    list.append(target.roadButton);
  }

  for (const target of gaps) renderSaved(target);
  // Only saved corrections and the interval being edited need Leaflet layers.
  function continuousTarget(index) {
    const before = diary.track[index];
    const after = diary.track[index + 1];
    return before.correction ??= {
      continuous: true,
      before: before.point, after: after.point,
      gap: {
        before: before.id, after: after.id, start: before.time, end: after.time,
        waypoints: diary.saved?.[before.id] ?? [],
      },
      line: L.polyline([], {color: "#aa460a", weight: 4, dashArray: "8 5", interactive: false}),
    };
  }

  function showInterval() {
    const index = Number(diary.slider.value);
    const fix = diary.track[index];
    selected = fix.correction;
    if (!fix.editableAfter) {
      intervalList.textContent = index === diary.track.length - 1
        ? "Letzter Messpunkt des Tages. Gehe eine Messung zurück, um den vorherigen Abschnitt zu wählen."
        : "Hier endet der bearbeitbare Abschnitt.";
      return;
    }
    const points = selected?.gap.waypoints ?? [];
    intervalList.replaceChildren(fix.time + " – " + diary.track[index + 1].time,
      action("Wegpunkt hinzufügen", () => {
        selected = continuousTarget(index);
        open(selected, points.length, null, null, true);
      }));
    points.forEach(({id}, position) => {
      const edit = action("Wegpunkt " + (position + 1) + " bearbeiten",
        () => open(fix.correction, position, id, null, true));
      edit.dataset.waypointId = id;
      intervalList.append(edit);
    });
  }

  if (diary && intervalList) {
    diary.track.forEach((fix, index) => {
      if (fix.editableAfter && diary.saved?.[fix.id]?.length) renderSaved(continuousTarget(index));
    });
    map.on("diaryselect", showInterval);
    showInterval();
  }
  pathMode?.addEventListener("change", () => {
    if (roadsEnabled()) return;
    for (const target of gaps) {
      target.manualRoad = false;
      deactivateRoad(target);
    }
    roadSummary();
  });

  form.addEventListener("input", () => {
    if (!active || saving || !lat.validity.valid || !lon.validity.valid) return;
    drawPreview(lat.valueAsNumber, lon.valueAsNumber);
  });

  async function persist(deleting) {
    if (saving || !active) return;
    const {target, index, id} = active;
    const data = requestData(target);
    if (id !== null) data.set("waypoint", id);
    if (!deleting) {
      data.set("latitude", lat.value);
      data.set("longitude", lon.value);
      if (id === null) {
        const points = target.gap.waypoints;
        data.set("left", points[index - 1]?.id ?? "");
        data.set("right", points[index]?.id ?? "");
      }
    }
    saving = true;
    announce("");
    error.textContent = "";
    for (const control of [lat, lon, submit, remove, cancel]) control.disabled = true;
    marker.dragging.disable();
    try {
      const response = await fetch(deleting ? form.dataset.deleteUrl : form.action, {
        method: "POST", body: data, headers: {Accept: "application/json"},
      });
      if (response.redirected || response.status === 401 || response.status === 403) {
        error.textContent = "Die Sitzung oder die Formularfreigabe ist abgelaufen. Kopiere die Koordinaten und lade die Seite neu.";
        return;
      }
      if (!response.ok) {
        const messages = {
          400: "Bitte prüfe die Koordinaten und das Datum.",
          404: "Abschnitt oder Wegpunkt nicht mehr verfügbar. Lade den Tag neu.",
          409: "Die Wegpunkte wurden inzwischen geändert. Kopiere die Koordinaten und lade den Tag neu.",
        };
        error.textContent = messages[response.status] || "Speichern fehlgeschlagen (HTTP " + response.status + "). Bitte erneut versuchen.";
        return;
      }
      const result = await response.json();
      close();
      target.gap.waypoints = result.waypoints;
      renderSaved(target);
      pathMode?.dispatchEvent(new Event("change"));
      refreshRoad(target);
      focusGap(target, deleting ? null : result.id);
      announce(deleting ? "Wegpunkt entfernt." : "Wegpunkt gespeichert.");
    } catch {
      error.textContent = "Die Änderung konnte nicht gespeichert werden. Versuche es erneut.";
    } finally {
      for (const control of [lat, lon, submit, remove, cancel]) control.disabled = false;
      if (active) marker.dragging.enable();
      saving = false;
    }
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    persist(false);
  });
  form.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !saving) close(true);
  });
  cancel.addEventListener("click", () => close(true));
  remove.addEventListener("click", () => persist(true));

  function segmentNear(point) {
    let candidate = null;
    let closest = 12;
    for (const target of gaps) {
      if (!map.hasLayer(target.line)) continue;
      const vertices = geometry(target).map((vertex) => map.latLngToLayerPoint(vertex));
      for (let i = 1; i < vertices.length; i++) {
        const distance = L.LineUtil.pointToSegmentDistance(point, vertices[i - 1], vertices[i]);
        if (distance < closest) {
          candidate = {target, index: i - 1};
          closest = distance;
        }
      }
    }
    return candidate;
  }

  container.addEventListener("pointerdown", (event) => {
    if (saving || press || !event.isPrimary || event.button !== 0 ||
        event.target.closest(".leaflet-control, .leaflet-popup, .leaflet-marker-icon")) return;
    const point = map.mouseEventToLayerPoint(event);
    const segment = segmentNear(point);
    if (!segment) return;
    event.preventDefault();
    event.stopPropagation();
    press = {...segment, point, pointerId: event.pointerId, moved: false, pan: map.dragging.enabled()};
    if (press.pan) map.dragging.disable();
    container.setPointerCapture(event.pointerId);
  }, {capture: true});

  container.addEventListener("pointermove", (event) => {
    if (!press || event.pointerId !== press.pointerId) return;
    const point = map.mouseEventToLayerPoint(event);
    if (!press.moved && point.distanceTo(press.point) < 4) return;
    const position = map.layerPointToLatLng(point);
    if (!press.moved) {
      open(press.target, press.index, null, position);
      press.moved = true;
    } else {
      preview(position);
    }
  });

  function endPress(event) {
    if (!press || event.pointerId !== press.pointerId) return;
    const {target, index, point, moved, pan} = press;
    press = null;
    if (pan) map.dragging.enable();
    if (event.type === "pointercancel") {
      if (moved) close();
    } else if (moved) {
      preview(map.mouseEventToLatLng(event));
      announce("Speichere den neuen Wegpunkt im Formular unter der Karte.");
    } else {
      const position = map.layerPointToLatLng(point);
      const content = document.createElement("div");
      const heading = document.createElement("p");
      heading.textContent = "Messlücke · " + target.gap.start + " – " + target.gap.end;
      content.append(heading, action("Wegpunkt hinzufügen", () => open(target, index, null, position, true)));
      target.popupRoadButton = action("", () => toggleRoad(target));
      syncRoadControls(target);
      content.append(target.popupRoadButton);
      target.line.setPopupContent(content).openPopup(position);
    }
  }

  container.addEventListener("pointerup", endPress);
  container.addEventListener("pointercancel", endPress);
  container.addEventListener("lostpointercapture", (event) => {
    if (!press || event.pointerId !== press.pointerId) return;
    if (press.pan) map.dragging.enable();
    if (press.moved) close();
    press = null;
  });
};
