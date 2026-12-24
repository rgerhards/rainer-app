window.enableTimelineWaypoints = (map, gaps) => {
  const form = document.getElementById("timeline-waypoint-editor");
  if (!form || !gaps.length) return;

  const container = map.getContainer();
  const status = document.getElementById("timeline-waypoint-status");
  const interval = document.getElementById("timeline-waypoint-interval");
  const error = document.getElementById("timeline-waypoint-error");
  const cancel = form.querySelector("[data-waypoint-cancel]");
  const remove = form.querySelector("[data-waypoint-delete]");
  const submit = form.querySelector('button[type="submit"]');
  const lat = form.elements.latitude;
  const lon = form.elements.longitude;
  const visibleButtons = new Map(
    Array.from(document.querySelectorAll("[data-waypoint-gap]"), (button) => [Number(button.dataset.waypointGap), button]),
  );
  let active;
  let marker;
  let press;
  let saving = false;

  function redraw(target, waypoint) {
    const {before, after, line} = target;
    if (!waypoint) {
      line.setLatLngs([before, after]);
      return;
    }
    const lng = waypoint.longitude + 360 * Math.round((before[1] - waypoint.longitude) / 360);
    line.setLatLngs([before, [waypoint.latitude, lng], after]);
  }

  function announce(message) {
    status.hidden = !message;
    status.textContent = message;
  }

  function focusGap(target) {
    const button = visibleButtons.get(target.index);
    if (button && (!button.closest("details") || button.closest("details").open)) button.focus();
    else container.focus();
  }

  function close(restoreFocus = false) {
    if (!active) return;
    redraw(active, active.gap.waypoint);
    marker.remove();
    form.hidden = true;
    if (restoreFocus) focusGap(active);
    active = null;
  }

  function preview(point) {
    const {lat: latitude, lng: longitude} = point.wrap();
    lat.value = latitude.toFixed(6);
    lon.value = longitude.toFixed(6);
    redraw(active, {latitude, longitude});
    marker.setLatLng(active.line.getLatLngs()[1]);
  }

  function open(target, point, focus = false) {
    close();
    map.closePopup();
    announce("");
    error.textContent = "";
    active = target;
    const saved = target.gap.waypoint;
    const start = map.latLngToLayerPoint(target.before);
    const end = map.latLngToLayerPoint(target.after);
    const initial = point ?? (saved
      ? L.latLng(saved.latitude, saved.longitude)
      : map.layerPointToLatLng(start.add(end).divideBy(2)));
    marker = L.marker(initial, {
      draggable: true, keyboard: false, alt: "Manueller Wegpunkt", zIndexOffset: 500,
    }).addTo(map);
    marker.on("drag", () => preview(marker.getLatLng()));
    interval.textContent = target.gap.start + " – " + target.gap.end;
    remove.hidden = !saved;
    form.hidden = false;
    preview(initial);
    if (focus) lat.focus();
  }

  function renderSaved(target) {
    redraw(target, target.gap.waypoint);
    const label = target.gap.waypoint ? "Wegpunkt bearbeiten" : "Verlauf korrigieren";
    const content = document.createElement("div");
    const text = document.createElement("p");
    text.textContent = "Messlücke · " + target.gap.start + " – " + target.gap.end;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "button secondary timeline-waypoint-edit";
    button.textContent = label;
    button.addEventListener("click", () => { if (!saving) open(target, null, true); });
    content.append(text, button);
    target.line.setPopupContent(content);
    const listButton = visibleButtons.get(target.index);
    if (listButton) {
      listButton.textContent = label;
      listButton.hidden = false;
    }
  }

  for (const target of gaps) {
    renderSaved(target);
    visibleButtons.get(target.index)?.addEventListener("click", () => {
      if (!saving) open(target, null, true);
    });
  }

  form.addEventListener("input", () => {
    if (!active || saving || !lat.validity.valid || !lon.validity.valid) return;
    redraw(active, {latitude: lat.valueAsNumber, longitude: lon.valueAsNumber});
    marker.setLatLng(active.line.getLatLngs()[1]);
  });

  async function persist(deleting) {
    if (saving || !active) return;
    const target = active;
    const data = new FormData(form);
    data.set("before", target.gap.before);
    data.set("after", target.gap.after);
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
          404: "Die Messlücke ist nicht mehr verfügbar. Kopiere die Koordinaten und lade den Tag neu.",
        };
        error.textContent = messages[response.status] || "Speichern fehlgeschlagen (HTTP " + response.status + "). Bitte erneut versuchen.";
        return;
      }
      const result = await response.json();
      target.gap.waypoint = deleting ? null : result;
      close();
      renderSaved(target);
      focusGap(target);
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

  function targetNear(point) {
    let candidate = null;
    let closest = 12;
    for (const target of gaps) {
      const vertices = target.line.getLatLngs().map((vertex) => map.latLngToLayerPoint(vertex));
      for (let i = 1; i < vertices.length; i++) {
        const distance = L.LineUtil.pointToSegmentDistance(point, vertices[i - 1], vertices[i]);
        if (distance < closest) {
          candidate = target;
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
    const target = targetNear(point);
    if (!target) return;
    event.preventDefault();
    event.stopPropagation();
    press = {target, point, pointerId: event.pointerId, moved: false, pan: map.dragging.enabled()};
    if (press.pan) map.dragging.disable();
    container.setPointerCapture(event.pointerId);
  }, {capture: true});

  container.addEventListener("pointermove", (event) => {
    if (!press || event.pointerId !== press.pointerId) return;
    const point = map.mouseEventToLayerPoint(event);
    if (!press.moved && point.distanceTo(press.point) < 4) return;
    const position = map.layerPointToLatLng(point);
    if (!press.moved) {
      open(press.target, position);
      press.moved = true;
    } else {
      preview(position);
    }
  });

  function endPress(event) {
    if (!press || event.pointerId !== press.pointerId) return;
    const {target, point, moved, pan} = press;
    press = null;
    if (pan) map.dragging.enable();
    if (event.type === "pointercancel") {
      if (moved) close();
    } else if (moved) {
      preview(map.mouseEventToLatLng(event));
      announce("Wegpunkt verschoben. Speichere die Änderung im Formular unter der Karte.");
    } else {
      target.line.openPopup(map.layerPointToLatLng(point));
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
