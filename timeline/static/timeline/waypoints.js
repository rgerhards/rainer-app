window.enableTimelineWaypoints = (map, gaps, pathMode, diary, panes, showDiary) => {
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
  const clock = form.elements.recorded_at;
  const localClock = new Intl.DateTimeFormat("de-DE", {
    timeZone: "Europe/Berlin", hour: "2-digit", minute: "2-digit", second: "2-digit", fractionalSecondDigits: 3,
  });
  const clockValue = instant => localClock.format(instant).replace(",", ".");
  const lists = new Map(
    Array.from(document.querySelectorAll("[data-waypoint-gap]"), (list) => [Number(list.dataset.waypointGap), list]),
  );
  const savedIcon = L.divIcon({className: "timeline-waypoint-marker", iconSize: [14, 14]});
  const roadStatus = document.getElementById("timeline-road-status");
  const anchored = new Set();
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
    drawAnchored();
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

  function showEditor(focus) {
    form.querySelector("details").open = focus;
    form.hidden = false;
    if (focus) lat.focus({preventScroll: true});
    form.scrollIntoView({block: "nearest"});
  }

  function open(target, index, id, point, focus = false) {
    if (saving) return;
    showDiary();
    map.fire("timelinewaypointedit");
    close();
    map.closePopup();
    announce("");
    error.textContent = "";
    const vertices = geometry(target);
    if (target.continuous) {
      target.line.addTo(map);
      if (!point) map.fitBounds(vertices, {padding: [32, 32], maxZoom: 18, animate: false});
    }
    const initial = point ?? (id === null
      ? map.layerPointToLatLng(map.latLngToLayerPoint(vertices[index])
        .add(map.latLngToLayerPoint(vertices[index + 1])).divideBy(2))
      : L.latLng(vertices[index + 1]));
    active = {target, index, id};
    drawAnchored();
    clock.disabled = !target.continuous;
    form.querySelector("[data-manual-clock]").hidden = clock.disabled;
    if (target.continuous) {
      const points = target.gap.waypoints;
      const left = points[index - 1]?.recorded_at ?? target.startAt;
      const right = points[index + (id === null ? 0 : 1)]?.recorded_at ?? target.endAt;
      const instant = id === null ? Math.floor((Date.parse(left) + Date.parse(right)) / 2)
        : Date.parse(points[index].recorded_at);
      active.left = left;
      active.right = right;
      active.initial = instant;
      clock.value = clockValue(instant);
    }
    deactivateRoad(target);
    roadSummary();
    if (id !== null) target.markers[index].remove();
    marker = L.marker(initial, {
      draggable: true, keyboard: false, alt: "Manueller Wegpunkt", zIndexOffset: 500,
      pane: panes.marker, shadowPane: panes.shadow,
    }).addTo(map);
    marker.on("drag", () => preview(marker.getLatLng()));
    title.textContent = id === null ? "Wegpunkt hinzufügen" : "Wegpunkt " + (index + 1) + " bearbeiten";
    interval.textContent = target.continuous
      ? active.left.slice(11, 19) + " – " + active.right.slice(11, 19)
      : target.gap.start + " – " + target.gap.end;
    remove.hidden = id === null;
    preview(initial);
    // Keep the map under the pointer until the drop position is final.
    if (!press) showEditor(focus);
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
      button.hidden = Boolean(target.gap.waypoints.length);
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
        pane: panes.overlay,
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

  function drawAnchored() {
    const displayed = {};
    for (const target of anchored) {
      target.matched?.remove();
      target.matched = null;
      if (pathMode?.dataset.comparing) {
        target.line.remove();
        continue;
      }
      const {routes = {}} = target.gap;
      let kind;
      if (active?.target !== target) {
        if (pathMode?.value === "foot") kind = "foot";
        if (pathMode?.value === "roads") kind = "road";
        if (pathMode?.value === "both") kind = target.walking ? "foot" : "road";
      }
      if (!routes[kind]) {
        if (!map.hasLayer(target.line)) target.line.addTo(map);
        continue;
      }
      target.line.remove();
      let longitude = target.before[1];
      const vertices = routes[kind].map(([latitude, lng]) => {
        longitude = unwrap(longitude, lng);
        return [latitude, longitude];
      });
      displayed[kind] ??= vertices;
      target.matched = L.polyline(vertices, {
        pane: panes.overlay,
        color: kind === "foot" ? "#94235b" : "#3158ab", weight: kind === "foot" ? 5 : 4,
        dashArray: kind === "foot" ? "10 4" : "10 6",
        smoothFactor: 0, interactive: false, timelinePathKind: kind,
      }).addTo(map);
    }
    if (pathMode) map.fire("manualroutes", {routes: displayed});
  }

  function renderSaved(target) {
    const points = target.gap.waypoints;
    if (points.length) anchored.add(target);
    else {
      target.matched?.remove();
      anchored.delete(target);
    }
    const vertices = geometry(target);
    target.line.setLatLngs(vertices);
    target.markers?.forEach((pin) => pin.remove());
    target.markers = points.map(({id}, index) => {
      const label = target.continuous ? points[index].time + " · Manuell eingefügt · Wegpunkt bearbeiten"
        : "Wegpunkt " + (index + 1) + " bearbeiten";
      return L.marker(vertices[index + 1], {pane: panes.marker, icon: savedIcon, title: label, alt: label})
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
    const points = diary.saved?.[before.id] ?? [];
    const after = diary.track[index + points.length + 1];
    return before.correction ??= {
      continuous: true,
      walking: before.walking,
      startAt: before.at, endAt: after.at,
      before: before.point, after: after.point,
      gap: {
        before: before.id, after: after.id, start: before.time, end: after.time,
        waypoints: points, routes: before.routes,
      },
      line: L.polyline([], {pane: panes.overlay, color: "#b64c19", weight: 4, interactive: false}),
    };
  }

  function showInterval() {
    const index = Number(diary.slider.value);
    const fix = diary.track[index];
    const parent = fix.parentIndex ?? index;
    selected = diary.track[parent].correction;
    if (!fix.editableAfter && !fix.manual) {
      intervalList.textContent = index === diary.track.length - 1
        ? "Letzter Messpunkt des Tages. Gehe eine Messung zurück, um den vorherigen Abschnitt zu wählen."
        : "Hier endet der bearbeitbare Abschnitt.";
      return;
    }
    intervalList.replaceChildren(fix.time + " – " + diary.track[index + 1].time,
      action("Wegpunkt hinzufügen", () => {
        selected = continuousTarget(parent);
        open(selected, index - parent, null, null, true);
      }));
    if (fix.manual) {
      const edit = action("Wegpunkt bearbeiten", () => open(selected, fix.position, fix.id, null, true));
      edit.dataset.waypointId = fix.id;
      intervalList.append(edit);
    }
  }

  if (diary && intervalList) {
    diary.track.forEach((fix, index) => {
      if (fix.editableAfter && diary.saved?.[fix.id]?.length) renderSaved(continuousTarget(index));
    });
    map.on("diaryselect", showInterval);
    showInterval();
  }
  drawAnchored();
  pathMode?.addEventListener("change", () => {
    drawAnchored();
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
      if (target.continuous) {
        // Use the offsets at both boundaries, including a daylight saving transition.
        const {left, right, initial} = active;
        const choices = [left, right].map(at => at.slice(0, 10) + "T" + clock.value + at.slice(-6));
        const normalized = new Date(clock.valueAsNumber).toISOString().slice(11, 23);
        const instant = choices.sort((a, b) => Math.abs(Date.parse(a) - initial) - Math.abs(Date.parse(b) - initial))
          .find(at => Date.parse(left) < Date.parse(at) && Date.parse(at) < Date.parse(right)
            && clockValue(Date.parse(at)) === normalized);
        if (!instant) {
          error.textContent = "Wähle eine Uhrzeit zwischen den beiden benachbarten Punkten.";
          clock.focus();
          return;
        }
        data.set("recorded_at", instant);
      }
      data.set("latitude", lat.value);
      data.set("longitude", lon.value);
      if (id === null) {
        const points = target.gap.waypoints;
        data.set("left", points[index - 1]?.id ?? "");
        data.set("right", points[index]?.id ?? "");
      }
    }
    saving = true;
    clock.disabled = true;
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
          400: "Bitte prüfe die Koordinaten und die Zeitangaben.",
          404: "Abschnitt oder Wegpunkt nicht mehr verfügbar. Lade den Tag neu.",
          409: "Die Wegpunkte wurden inzwischen geändert. Kopiere die Koordinaten und lade den Tag neu.",
        };
        error.textContent = messages[response.status] || "Speichern fehlgeschlagen (HTTP " + response.status + "). Bitte erneut versuchen.";
        return;
      }
      const result = await response.json();
      if (target.continuous) {
        try {
          sessionStorage.setItem("diary-selection:" + location.pathname + location.search,
            String(deleting ? target.gap.before : result.id));
          if (editing) {
            const {lat, lng} = map.getCenter();
            sessionStorage.setItem(viewKey, JSON.stringify([lat, lng, map.getZoom()]));
          }
        } catch { /* Reload even when storage is disabled. */ }
        history.replaceState(null, "", editing ? "#timeline-map-panel" : "#diary-track");
        location.reload();
        return;
      }
      close();
      target.gap.waypoints = result.waypoints;
      target.gap.routes = result.routes;
      target.manualRoad = false;
      renderSaved(target);
      pathMode?.dispatchEvent(new Event("change"));
      refreshRoad(target);
      focusGap(target, deleting ? null : result.id);
      announce(deleting ? "Wegpunkt entfernt." : "Wegpunkt gespeichert.");
    } catch {
      error.textContent = "Die Änderung konnte nicht gespeichert werden. Versuche es erneut.";
    } finally {
      clock.disabled = !target.continuous;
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

  const editMap = document.getElementById("diary-map-edit");
  const viewKey = "diary-map-edit:" + location.pathname + location.search;
  const hint = document.getElementById("diary-map-hint");
  const highlight = L.layerGroup();
  let editing = false;
  let previousMode;
  let edges = [];
  let hovered;

  function clearHighlight() {
    hovered = null;
    highlight.clearLayers();
    container.style.cursor = "";
  }

  function projectEdges() {
    clearHighlight();
    edges = [];
    if (!editing) return;
    // The cursor already includes saved manual points in chronological order.
    const projected = diary.track.map(fix => map.latLngToLayerPoint(fix.point));
    diary.track.forEach((fix, i) => {
      if (!fix.editableAfter && !fix.manual) return;
      const a = projected[i];
      const b = projected[i + 1];
      edges.push({i, a, b, label: fix.time + " – " + diary.track[i + 1].time,
        left: Math.min(a.x, b.x), right: Math.max(a.x, b.x),
        top: Math.min(a.y, b.y), bottom: Math.max(a.y, b.y)});
    });
  }

  function hits(point, radius) {
    const matches = [];
    for (const edge of edges) {
      if (point.x < edge.left - radius || point.x > edge.right + radius ||
          point.y < edge.top - radius || point.y > edge.bottom + radius) continue;
      const distance = L.LineUtil.pointToSegmentDistance(point, edge.a, edge.b);
      if (distance <= radius) matches.push({edge, distance});
    }
    matches.sort((a, b) => a.distance - b.distance);
    return matches.filter(hit => hit.distance <= matches[0].distance + 2).map(hit => hit.edge);
  }

  function showEdge(edge) {
    if (edge === hovered) return;
    clearHighlight();
    if (!edge) return;
    hovered = edge;
    container.style.cursor = "crosshair";
    const points = [diary.track[edge.i].point, diary.track[edge.i + 1].point];
    L.polyline(points, {pane: panes.overlay, color: "#005aa3", weight: 6, interactive: false}).addTo(highlight);
    for (const p of points) {
      L.circleMarker(p, {pane: panes.overlay, color: "#005aa3", fillColor: "#fff", fillOpacity: 1,
        weight: 3, radius: 6, interactive: false}).addTo(highlight);
    }
    // At street zoom both fixes can be far outside the viewport.
    const viewport = L.bounds(map.containerPointToLayerPoint([0, 0]),
      map.containerPointToLayerPoint(map.getSize()));
    const visible = L.LineUtil.clipSegment(edge.a, edge.b, viewport);
    if (visible) {
      const middle = visible[0].add(visible[1]).divideBy(2);
      const below = middle.y - viewport.min.y < 55;
      L.tooltip({pane: panes.tooltip, direction: below ? "bottom" : "top", offset: [0, below ? 10 : -10]})
        .setContent(edge.label).setLatLng(map.layerPointToLatLng(middle)).addTo(highlight);
    }
  }

  if (editMap && diary) {
    editMap.hidden = false;
    editMap.addEventListener("click", () => {
      if (saving || press) return;
      editing = !editing;
      map.closePopup();
      editMap.setAttribute("aria-pressed", String(editing));
      editMap.textContent = editing ? "Bearbeiten beenden" : "Strecke bearbeiten";
      hint.hidden = !editing;
      if (editing) previousMode = pathMode.value;
      pathMode.disabled = editing;
      pathMode.value = editing ? "original" : previousMode;
      pathMode.dispatchEvent(new Event("change"));
      if (editing) highlight.addTo(map);
      else highlight.remove();
      projectEdges();
    });
    map.on("moveend resize", projectEdges);
    container.addEventListener("pointerleave", clearHighlight);
    // Continue placing points in the same viewport after the saved route reloads.
    try {
      const saved = sessionStorage.getItem(viewKey);
      sessionStorage.removeItem(viewKey);
      if (saved && location.hash === "#timeline-map-panel") {
        const [lat, lng, zoom] = JSON.parse(saved);
        if ([lat, lng, zoom].every(Number.isFinite)) {
          requestAnimationFrame(() => {
            editMap.click();
            map.setView([lat, lng], zoom, {animate: false});
            document.getElementById("timeline-map-panel").scrollIntoView({block: "start"});
          });
        }
      }
    } catch { /* Storage is optional. */ }
  }

  function edgeTarget(edge) {
    const parent = diary.track[edge.i].parentIndex ?? edge.i;
    return {target: continuousTarget(parent), index: edge.i - parent};
  }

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
    const choices = editing ? hits(point, event.pointerType === "touch" ? 16 : 9) : [];
    const segment = choices.length ? edgeTarget(choices[0]) : segmentNear(point);
    if (!segment) return;
    if (active && editing) {
      event.preventDefault();
      event.stopPropagation();
      form.scrollIntoView({block: "nearest"});
      submit.focus({preventScroll: true});
      return;
    }
    clearHighlight();
    event.preventDefault();
    event.stopPropagation();
    press = {...segment, choices, point, pointerId: event.pointerId, moved: false, pan: map.dragging.enabled()};
    if (press.pan) map.dragging.disable();
    container.setPointerCapture(event.pointerId);
  }, {capture: true});

  container.addEventListener("pointermove", (event) => {
    if (editing && !press && !active && event.pointerType === "mouse" && !event.buttons) {
      showEdge(event.target.closest(".leaflet-control, .leaflet-popup, .leaflet-marker-icon")
        ? null : hits(map.mouseEventToLayerPoint(event), 9)[0]);
    }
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
    const {target, index, point, moved, pan, choices} = press;
    press = null;
    if (pan) map.dragging.enable();
    if (event.type === "pointercancel") {
      if (moved) close();
    } else if (choices.length > 1) {
      if (moved) close();
      const position = map.mouseEventToLatLng(event);
      const content = document.createElement("div");
      content.textContent = "Wann warst du hier?";
      for (const edge of choices) {
        const button = action(edge.label, () => {
          const choice = edgeTarget(edge);
          open(choice.target, choice.index, null, position);
        });
        button.addEventListener("mouseenter", () => showEdge(edge));
        button.addEventListener("focus", () => showEdge(edge));
        content.append(document.createElement("br"), button);
      }
      L.popup({maxHeight: 220}).setLatLng(position).setContent(content)
        .on("remove", clearHighlight).openOn(map);
    } else if (target.continuous && !moved) {
      open(target, index, null, map.layerPointToLatLng(point));
    } else if (moved) {
      preview(map.mouseEventToLatLng(event));
      showEditor(false);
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
