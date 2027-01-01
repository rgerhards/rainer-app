(() => {
  const container = document.getElementById("timeline-map");
  const data = document.getElementById("timeline-map-points");
  if (!container || !data || !window.L) return;

  const rawSegments = JSON.parse(data.textContent);
  const wifiData = document.getElementById("timeline-wifi-visits");
  const wifiVisits = wifiData ? JSON.parse(wifiData.textContent) : [];
  if (!rawSegments.length && !wifiVisits.length) return;

  const referenceLongitude = rawSegments[0]?.[0]?.[1] ?? wifiVisits[0].point[1];
  function wrapLongitude(longitude, reference) {
    return longitude + 360 * Math.round((reference - longitude) / 360);
  }
  function unwrapLine(segment, previousLongitude = referenceLongitude) {
    return segment.map(([latitude, longitude]) => {
      const wrapped = wrapLongitude(longitude, previousLongitude);
      previousLongitude = wrapped;
      return [latitude, wrapped];
    });
  }
  const segments = rawSegments.map((segment) => unwrapLine(segment));
  const map = L.map(container, {minZoom: 0, maxZoom: 19, scrollWheelZoom: true, preferCanvas: true});
  map.attributionControl.setPrefix(false);
  const sourceData = document.getElementById("timeline-map-sources");
  const sources = sourceData ? JSON.parse(sourceData.textContent) : [{segments: segments.length}];
  const visibility = document.getElementById("timeline-source-visibility");
  const toggles = new Map(Array.from(visibility?.querySelectorAll("[data-source-key]") ?? [],
    (input) => [input.dataset.sourceKey, input]));
  const preferences = new Map();
  const key = "rainer.timeline.sources." + visibility?.dataset.account;
  if (visibility) {
    try {
      for (const [source, checked] of Object.entries(JSON.parse(localStorage.getItem(key) ?? "{}"))) {
        if (typeof checked === "boolean") preferences.set(source, checked);
      }
    } catch { /* An unavailable or malformed preference leaves the default in effect. */ }
    for (const [source, input] of toggles) {
      input.checked = preferences.get(source) ?? (!toggles.has("diary") || source === "diary");
    }
  }
  const sourceVisible = (source) => toggles.get(source)?.checked ?? true;
  function sourcePane(source, kind = "overlay") {
    if (!toggles.has(source)) return kind + "Pane";
    const name = "source-" + source + "-" + kind;
    if (!map.getPane(name)) {
      const pane = map.createPane(name);
      pane.classList.add("timeline-source-layer-" + source);
      pane.style.zIndex = {overlay: 400, shadow: 500, marker: 600, tooltip: 650}[kind];
      pane.hidden = !sourceVisible(source);
    }
    return name;
  }
  const eventData = document.getElementById("timeline-events-data");
  if (eventData) {
    const events = JSON.parse(eventData.textContent);
    const selection = document.getElementById("timeline-selection");
    const selectionTitle = document.getElementById("timeline-selection-title");
    const selectionLink = document.getElementById("timeline-selection-link");
    const buttons = new Map();
    const markers = new Map();
    let active = null;
    function selectEvent(index, fromMap, initial = false) {
      if (active !== null) {
        buttons.get(active).setAttribute("aria-pressed", "false");
        markers.get(active).getElement()?.classList.remove("is-selected");
        markers.get(active).setZIndexOffset(0);
      }
      active = index;
      const marker = markers.get(index);
      const button = buttons.get(index);
      button.setAttribute("aria-pressed", "true");
      marker.getElement().classList.add("is-selected");
      marker.setZIndexOffset(1000);
      const {title, url} = events[index];
      if (!initial) map.fire("timelineevent", {instant: Date.parse(events[index].at)});
      selectionTitle.textContent = title;
      selectionLink.hidden = !url;
      if (url) selectionLink.href = url;
      else selectionLink.removeAttribute("href");
      selection.hidden = false;
      if (fromMap) {
        button.scrollIntoView({block: "nearest"});
        button.focus({preventScroll: true});
      } else if (!initial) {
        map.panTo(marker.getLatLng(), {animate: false});
      }
    }
    document.querySelectorAll("[data-timeline-event]").forEach((button) => {
      buttons.set(Number(button.dataset.timelineEvent), button);
    });
    events.forEach(({point, title, source_key}, index) => {
      const button = buttons.get(index);
      if (!button || !point) return;
      const marker = L.marker([point[0], wrapLongitude(point[1], referenceLongitude)], {
        icon: L.divIcon({className: "timeline-event-marker", html: String(index + 1), iconSize: [28, 28]}),
        title, alt: title, pane: sourcePane(source_key, "marker"),
      }).addTo(map);
      markers.set(index, marker);
      marker.on("click", () => selectEvent(index, true));
      button.addEventListener("click", () => selectEvent(index, false));
      button.hidden = !sourceVisible(source_key);
      map.on("timelinesourcevisibility", ({source, visible}) => {
        if (source !== source_key) return;
        button.hidden = !visible;
        if (!visible && active === index) {
          marker.getElement()?.classList.remove("is-selected");
          marker.setZIndexOffset(0);
          button.setAttribute("aria-pressed", "false");
          selection.hidden = true;
          active = null;
        }
      });
    });
    if (markers.size) {
      map.whenReady(() => {
        const index = Array.from(markers.keys()).find((value) => sourceVisible(events[value].source_key));
        if (index !== undefined) selectEvent(index, false, true);
      });
    }
  }
  for (const kind of ["road", "foot", "road-preview"]) {
    const legend = document.getElementById("timeline-source-" + kind);
    if (!legend) continue;
    const layers = new Set();
    map.on("layeradd layerremove", ({type, layer}) => {
      if (layer.options?.timelinePathKind !== kind) return;
      if (type === "layeradd") layers.add(layer);
      else layers.delete(layer);
      legend.hidden = layers.size === 0;
    });
  }
  const pathMode = document.getElementById("timeline-path-mode");
  if (pathMode) {
    const key = "rainer.timeline.path-mode." + pathMode.dataset.user;
    try {
      const saved = localStorage.getItem(key);
      if (Array.from(pathMode.options).some(({value}) => value === saved)) pathMode.value = saved;
    } catch {
      // The control still works when storage is disabled.
    }
    pathMode.addEventListener("change", () => {
      if (pathMode.disabled || pathMode.dataset.comparing) return;
      try {
        localStorage.setItem(key, pathMode.value);
      } catch {
        // Changing the current view does not require persistent storage.
      }
    });
    document.getElementById("timeline-path-choice").hidden = false;
  }
  const bounds = new Map();
  let segmentOffset = 0;
  for (const source of sources) {
    bounds.set(source.key, L.latLngBounds(segments.slice(segmentOffset, segmentOffset + source.segments).flat()));
    segmentOffset += source.segments;
  }
  const wifiBounds = L.latLngBounds([]);
  bounds.set("wifi", wifiBounds);
  const wifiMarkers = new Map();
  for (const visit of wifiVisits) {
    const [latitude, longitude] = visit.point;
    const point = [latitude, wrapLongitude(longitude, referenceLongitude)];
    const id = point.join(",");
    if (!wifiMarkers.has(id)) wifiMarkers.set(id, {point, visits: []});
    wifiMarkers.get(id).visits.push(visit);
  }
  for (const {point, visits} of wifiMarkers.values()) {
    wifiBounds.extend(point);
    const popup = document.createElement("ul");
    for (const {name, area, start, end} of visits) {
      const row = document.createElement("li");
      row.textContent = name + (area ? " · " + area : "") + " · " + start + " – " + end;
      popup.append(row);
    }
    L.marker(point, {title: visits[0].name, alt: "Bekannter Ort · " + visits[0].name,
      pane: sourcePane("wifi", "marker"), shadowPane: sourcePane("wifi", "shadow")})
      .bindPopup(popup)
      .addTo(map);
  }
  const editableGaps = [];
  let diaryTrack;
  let didFit = false;
  const fitPoints = () => {
    const visible = L.latLngBounds([]);
    for (const [source, extent] of bounds) {
      if (sourceVisible(source) && extent.isValid()) visible.extend(extent);
    }
    if (sourceVisible("diary")) editableGaps.forEach(({line}) => line.getLatLngs().forEach((point) => visible.extend(point)));
    if (!visible.isValid() && !didFit) {
      for (const extent of bounds.values()) if (extent.isValid()) visible.extend(extent);
    }
    if (!visible.isValid()) return;
    map.fitBounds(visible, {padding: [24, 24], maxZoom: 16});
    didFit = true;
  };
  if (sources.some(source => source.key === "diary" && (source.footSegments || source.footEdges || source.movement?.some(item => ["road", "drive"].includes(item.map_kind))))) {
    map.attributionControl.addAttribution('© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-Mitwirkende');
  }
  const aircraftColor = "#006a80";
  const diaryColor = () => pathMode?.dataset.comparing ? "#595d63" : "#b64c19";
  const flightColors = {google: "#30439f", diary: "#a2324f", aircraft: aircraftColor};
  const flightStroke = {dashArray: "16 8 3 8", lineCap: "butt", interactive: false};
  for (const source of sources) {
    const color = flightColors[source.key];
    if (!color) continue;
    for (const [from, to] of source.flightGaps ?? []) {
      const start = [from[0], wrapLongitude(from[1], referenceLongitude)];
      const end = [to[0], wrapLongitude(to[1], start[1])];
      bounds.get(source.key).extend(start).extend(end);
      const pane = sourcePane(source.key);
      const gap = L.layerGroup([
        L.polyline([start, end], {...flightStroke, pane, color: "#ffffff", weight: 7}),
        L.polyline([start, end], {...flightStroke, pane, color, weight: 4, timelineFlightGap: source.key}),
      ]).addTo(map);
      pathMode?.addEventListener("change", () => {
        if (pathMode.dataset.comparing) gap.remove();
        else if (!map.hasLayer(gap)) gap.addTo(map);
      });
    }
  }
  fitPoints();
  const styles = {
    tracks: {color: "#12735b"},
    health: {color: "#7145a0", dashArray: "7 7"},
    diary: {color: "#b64c19"},
    aircraft: {color: aircraftColor},
  };
  // Keep matched lines above every raw source, even after reloading a saved
  // mode. SVG only captures clicks on paths, leaving diary points accessible.
  const matchesPane = map.createPane("timelineMatches");
  matchesPane.style.zIndex = "420";
  matchesPane.classList.add("timeline-source-layer-diary");
  matchesPane.hidden = !sourceVisible("diary");
  const overlay = {pane: "timelineMatches", renderer: L.svg({pane: "timelineMatches"})};
  const corrections = new Map();

  function drawRemaining(original, matched, start, end, raw, foot) {
    if (start >= end) return;
    if (!matched) {
      raw.push(original.slice(start, end + 1));
      return;
    }
    if (matched.length !== original.length) {
      foot.push(matched);
      return;
    }
    const changed = (i) => matched[i].some((value, axis) => Math.abs(value - original[i][axis]) > 1e-8);
    let first = start;
    let footEdge = changed(first) || changed(first + 1);
    for (let i = first + 1; i < end; i++) {
      const nextFootEdge = changed(i) || changed(i + 1);
      if (nextFootEdge === footEdge) continue;
      (footEdge ? foot : raw).push(matched.slice(first, i + 1));
      first = i;
      footEdge = nextFootEdge;
    }
    (footEdge ? foot : raw).push(matched.slice(first, end + 1));
  }

  function drawSourceLines(group, source, style) {
    const roads = new Map();
    const dozeRoads = new Map();
    for (const section of source.key === "diary" ? source.movement ?? [] : []) {
      if (!section.geometry || !(section.map_kind === "drive" || (section.map_kind === "road" && !section.map_uncertain))) continue;
      if (section.doze_bridge) {
        dozeRoads.set(section.gap_index, section);
        continue;
      }
      if (!roads.has(section.segment)) roads.set(section.segment, []);
      roads.get(section.segment).push(section);
    }
    const footSegments = source.key === "diary" ? source.footSegments ?? {} : {};
    const footEdges = source.key === "diary" ? source.footEdges ?? {} : {};
    const pane = sourcePane(source.key);
    const rawOutline = L.polyline([], {pane, color: "#ffffff", weight: 8, interactive: false}).addTo(map);
    const rawLines = L.polyline([], {pane, ...style, weight: 4, interactive: false}).addTo(map);
    const estimated = L.featureGroup().addTo(map);
    function draw() {
      estimated.clearLayers();
      corrections.delete(source);
      const result = {shift: 0};
      const mode = pathMode?.value;
      const showRoads = mode === "roads" || mode === "both";
      const showFoot = mode === "foot" || mode === "both";
      const raw = [];
      const foot = [];
      group.forEach((original, segmentIndex) => {
        let path = showFoot ? footSegments[segmentIndex] : null;
        let sections = showRoads ? (roads.get(segmentIndex) ?? []).filter(section =>
          (!section.from_stay || !source.gaps[segmentIndex - 1]?.waypoints?.length) &&
          (!section.parking_return || (section.from_index > 0 &&
            !source.segmentWaypoints?.[source.points[segmentIndex][section.from_index - 1]?.id]?.length))
        ) : [];
        if (showFoot) {
          for (const [key, geometry] of Object.entries(footEdges[segmentIndex] ?? {})) {
            const i = Number(key);
            if (!sections.some(s => s.parking_return && s.from_index === i + 1)) {
              sections.push({from_index: i, to_index: i + 1, geometry, walking: true});
            }
          }
          sections.sort((a, b) => a.from_index - b.from_index);
        }
        // A manual line replaces its measured edge. Never draw a competing
        // estimate through it, or guess indices within a resampled path.
        if (source.segmentWaypoints && !pathMode?.dataset.comparing) {
          source.points[segmentIndex].forEach((sample, i) => {
            if (!source.segmentWaypoints[sample.id]?.length) return;
            sections = sections.filter(s => s.to_index <= i || s.from_index > i);
            sections.push({from_index: i, to_index: i + 1, manual: true});
            if (path) {
              if (path.length !== original.length) path = null;
              else {
                path = path.slice();
                path[i] = original[i];
                path[i + 1] = original[i + 1];
              }
            }
          });
          sections.sort((a, b) => a.from_index - b.from_index);
        }
        // Diary replacements keep their original indices for mixed foot/car segments.
        const matched = path?.length > 1 && (!sections.length || path.length === original.length)
          ? unwrapLine(path, original[0][1]) : null;
        if (matched?.length === original.length) {
          matched.forEach((point, i) => {
            const shift = map.distance(point, original[i]);
            if (shift > result.shift) {
              result.shift = shift;
              result.point = point;
            }
          });
        }
        const walking = new Set(sections.filter(s => s.walking).map(s => s.from_index));
        let start = 0;
        for (const section of sections) {
          const approach = section.parking_return ? section.from_index - 1 : section.from_index;
          drawRemaining(original, matched, start, approach, raw, foot);
          if (section.manual) {
            start = section.to_index;
            continue;
          }
          const shape = unwrapLine(section.geometry, original[section.from_index][1]);
          if (section.parking_return) {
            (showFoot ? foot : raw).push([original[approach], shape[0]]);
          }
          if (section.walking) {
            // Editing a neighboring edge can split a snapped run without
            // reloading the page. Attach its exposed ends to the raw fixes.
            if (!walking.has(section.from_index - 1)) shape[0] = original[section.from_index];
            if (!walking.has(section.to_index)) shape[shape.length - 1] = original[section.to_index];
            foot.push(shape);
            result.walk ??= shape;
            start = section.to_index;
            continue;
          }
          result.road ??= shape;
          L.polyline(shape, {...overlay, color: "#ffffff", weight: 8, interactive: false}).addTo(estimated);
          L.polyline(shape, {...overlay, color: "#3158ab", weight: 4, dashArray: "10 6", timelinePathKind: "road"}).bindPopup(
            (section.from_stay ? "Geschätzte Fahrt ab bekanntem Ort · " : "Geschätzter Straßenverlauf · ") + section.start_label + " – " + section.end_label,
          ).addTo(estimated);
          start = section.to_index;
        }
        drawRemaining(original, matched, start, original.length - 1, raw, foot);
      });
      if (showRoads) {
        for (const [gapIndex, section] of dozeRoads) {
          const gap = source.gaps[gapIndex];
          if (!gap?.doze_bridge || gap.waypoints?.length) continue;
          const before = group[gapIndex].at(-1);
          const shape = unwrapLine(section.geometry, before[1]);
          result.road ??= shape;
          L.polyline(shape, {...overlay, color: "#ffffff", weight: 8, interactive: false}).addTo(estimated);
          L.polyline(shape, {...overlay, color: "#3158ab", weight: 4, dashArray: "10 6", timelinePathKind: "road"}).bindPopup(
            "Geschätzter Straßenverlauf während Doze-Pause · " + section.start_label + " – " + section.end_label,
          ).addTo(estimated);
        }
      }
      rawOutline.setLatLngs(raw);
      rawLines.setLatLngs(raw);
      if (source.key === "diary") rawLines.setStyle({color: diaryColor()});
      if (foot.length) {
        result.point ??= foot[0][0];
        L.polyline(foot, {...overlay, color: "#fff", weight: 9, interactive: false}).addTo(estimated);
        L.polyline(foot, {...overlay, color: "#94235b", weight: 5, dashArray: "10 4", timelinePathKind: "foot"}).bindPopup(
          "Geschätzter Spazierweg",
        ).addTo(estimated);
      }
      if (result.road || foot.length) corrections.set(source, result);
    }
    if (source.key === "diary") pathMode?.addEventListener("change", draw);
    draw();
  }

  let offset = 0;
  sources.forEach((source) => {
    const style = styles[source.key] ?? {color: "#235ba8"};
    const pane = sourcePane(source.key);
    const group = segments.slice(offset, offset + source.segments);
    offset += source.segments;
    if (group.some((segment) => segment.length > 1) || source.movement?.some(s => s.doze_bridge && s.geometry)) {
      drawSourceLines(group, source, style);
    }
    if (source.key === "diary") {
      const measurementMarkers = [];
      // Bridges are display-only. Never add interpolated fixes to the time cursor.
      source.gaps.forEach((gap, i) => {
        if (!gap.connected || gap.flight) return;
        const before = group[i][group[i].length - 1];
        const after = group[i + 1][0];
        const lng = after[1] + 360 * Math.round((before[1] - after[1]) / 360);
        const endpoint = [after[0], lng];
        const line = L.polyline([before, endpoint], {
          pane, color: style.color, dashArray: gap.doze_bridge ? "5 9" : "9 8", weight: 3, opacity: 0.8, interactive: false,
        }).bindPopup((gap.doze_bridge ? "Doze-Pause · " : "Messlücke · ") + gap.start + " – " + gap.end).addTo(map);
        const replacesGap = source.movement?.some(s => s.geometry && s.map_kind === "drive" &&
          ((s.segment === i + 1 && s.from_stay) || (s.doze_bridge && s.gap_index === i)));
        const updateBridge = () => {
          const hidden = pathMode?.dataset.comparing ||
            (replacesGap && ["roads", "both"].includes(pathMode?.value) && !gap.waypoints.length);
          if (hidden) line.remove();
          else if (!map.hasLayer(line)) line.addTo(map);
        };
        pathMode?.addEventListener("change", updateBridge);
        updateBridge();
        editableGaps.push({index: i, gap, line, before, after: endpoint});
      });
      const track = [];
      const control = document.getElementById("diary-track");
      const slider = document.getElementById("diary-position");
      const prev = document.getElementById("diary-prev");
      const next = document.getElementById("diary-next");
      const time = document.getElementById("diary-time");
      const location = document.getElementById("diary-location");
      const visits = document.getElementById("diary-visits");
      const cursor = L.circleMarker([0, 0], {
        pane, color: "#fff", fillColor: "#142f55", weight: 3, radius: 9, fillOpacity: 1, interactive: false,
      });
      const uncertainty = L.circle([0, 0], {pane, color: "#142f55", weight: 1, interactive: false});
      const stride = Math.ceil(group.reduce((sum, segment) => sum + segment.length, 0) / 1500);
      // A gap splits the displayed times, but cannot prove a departure.
      function nearby(index) {
        const center = track[index].point;
        const periods = [];
        let count = 0;
        let inside = false;
        track.forEach((fix, i) => {
          if (map.distance(center, fix.point) > 60) {
            inside = false;
            return;
          }
          if (!inside) count++;
          if (!inside || fix.gap) periods.push({start: i, visit: count});
          periods[periods.length - 1].end = i;
          inside = true;
        });
        location.textContent = count + (count === 1 ? " Besuch" : " Besuche") +
          " im Umkreis · " + center[0].toFixed(5) + "°, " + L.latLng(center).wrap().lng.toFixed(5) + "°";
        visits.replaceChildren();
        periods.forEach(({start, end, visit}) => {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "button secondary";
          button.textContent = visit + ". · " + track[start].time +
            (end === start ? "" : " – " + track[end].time);
          if (start <= index && index <= end) button.setAttribute("aria-current", "true");
          button.addEventListener("click", () => select(start));
          visits.append(button);
        });
      }
      function select(index, focus = true, summarize = true) {
        const fix = track[index];
        slider.value = index;
        map.fire("diaryselect", {index});
        prev.disabled = index === 0;
        next.disabled = index === track.length - 1;
        time.textContent = fix.time + (fix.manual ? " · Manuell eingefügt" : " · ±" + Math.round(fix.accuracy) + " m") + " · Punkt " +
          (index + 1) + " von " + track.length +
          (fix.wifi ? " · nach WLAN-Aufenthalt" : fix.rest ? " · nach Ruhephase" : fix.gap ? " · nach Messlücke" : "");
        slider.setAttribute("aria-valuetext", time.textContent);
        if (fix.manual) uncertainty.remove();
        else uncertainty.setLatLng(fix.point).setRadius(fix.accuracy).addTo(map);
        cursor.setLatLng(fix.point).addTo(map).bringToFront();
        if (focus && sourceVisible("diary") && !map.getBounds().pad(-0.1).contains(fix.point)) map.panTo(fix.point, {animate: false});
        if (summarize) nearby(index);
      }
      group.forEach((segment, segmentIndex) => segment.forEach((point, pointIndex) => {
        const sample = source.points[segmentIndex][pointIndex];
        const index = track.length;
        const gap = pointIndex === 0 ? source.gaps[segmentIndex - 1] : null;
        const routes = source.manualRoutes?.[sample.id];
        const walking = routes && source.movement.some(s => s.mode === "foot" && s.segment === segmentIndex
          && s.from_index <= pointIndex && s.to_index > pointIndex);
        track.push({...sample, point, routes, walking, gap: Boolean(gap), rest: Boolean(gap?.rest), wifi: Boolean(gap?.wifi)});
        const inserted = source.segmentWaypoints?.[sample.id] ?? [];
        inserted.forEach((entry, position) => {
          track.push({...entry, at: entry.recorded_at, parentIndex: index, position,
            point: [entry.latitude, wrapLongitude(entry.longitude, point[1])]});
        });
        if (index % stride && pointIndex !== segment.length - 1) return;
        const radius = L.circle(point, {
          pane, radius: sample.accuracy, color: style.color, fillOpacity: 0.12, interactive: false,
        });
        const marker = L.circleMarker(point, {
          pane, color: "#ffffff", fillColor: style.color, fillOpacity: 1, weight: 1, radius: 5,
        }).bindPopup(`${sample.time} · Genauigkeit ca. ${Math.round(sample.accuracy)} m`)
          .on("popupopen", () => { select(index, false); radius.addTo(map).bringToBack(); })
          .on("popupclose", () => radius.remove())
          .addTo(map);
        measurementMarkers.push(marker);
      }));
      pathMode?.addEventListener("change", () => {
        measurementMarkers.forEach(marker => marker.setStyle({fillColor: diaryColor()}));
      });
      if (track.length && control) {
        diaryTrack = {track, saved: source.segmentWaypoints, slider};
        if (document.getElementById("diary-interval")) {
          map.on("timelineevent", ({instant}) => {
            const index = track.findLastIndex(fix => Date.parse(fix.at) <= instant);
            if (index >= 0 && instant <= Date.parse(track.at(-1).at)) select(index, false);
          });
        }
        slider.max = track.length - 1;
        slider.addEventListener("input", () => { map.closePopup(); select(Number(slider.value), true, false); });
        slider.addEventListener("change", () => nearby(Number(slider.value)));
        prev.addEventListener("click", () => { map.closePopup(); select(Number(slider.value) - 1); });
        next.addEventListener("click", () => { map.closePopup(); select(Number(slider.value) + 1); });
        control.hidden = false;
        let resume = 0;
        try {
          const key = "diary-selection:" + window.location.pathname + window.location.search;
          const saved = sessionStorage.getItem(key);
          sessionStorage.removeItem(key);
          if (saved) resume = Math.max(0, track.findIndex(fix => String(fix.id) === saved));
        } catch { /* Storage is optional. */ }
        select(resume, resume > 0);
        const departures = new Map();
        track.forEach((fix, index) => {
          if (fix.departure) departures.set(fix.departure, index);
        });
        document.querySelectorAll("[data-wifi-departure]").forEach((button) => {
          const index = departures.get(button.dataset.wifiDeparture);
          if (index === undefined) return;
          button.hidden = false;
          button.addEventListener("click", () => {
            map.closePopup();
            select(index);
            if (sourceVisible("diary")) container.scrollIntoView({block: "start"});
          });
        });
      }
      source.stays.forEach((stay) => {
        const [latitude, longitude] = stay.coordinates;
        const wrappedLongitude = longitude + 360 * Math.round((referenceLongitude - longitude) / 360);
        L.circleMarker([latitude, wrappedLongitude], {
          pane, color: style.color, fill: false, weight: 3, radius: 10, interactive: false,
        }).addTo(map);
      });
      return;
    }
    group.filter((segment) => segment.length === 1).forEach(([point]) => {
      L.circleMarker(point, {
        pane, color: "#ffffff", fillColor: style.color, fillOpacity: 1, weight: 2, radius: 7,
      }).addTo(map);
    });
  });

  if (pathMode) {
    const status = document.getElementById("timeline-path-status");
    const focus = document.getElementById("timeline-path-focus");
    const manual = {};
    map.on("manualroutes", ({routes}) => {
      manual.road = routes.road;
      manual.walk = routes.foot;
      manual.point = routes.foot?.[0];
      describe();
    });
    function describe() {
      const mode = pathMode.value;
      const active = [...corrections.values(), manual];
      const road = active.find(item => item.road)?.road;
      const foot = active.filter(item => item.point).sort((a, b) => b.shift - a.shift)[0];
      const labels = [];
      if (mode === "roads" || mode === "both") {
        labels.push(road ? "Straßen angepasst (blau)" : "Straßen ohne sichere Zuordnung");
      }
      if (mode === "foot" || mode === "both") {
        labels.push(foot ? "Spazierwege angepasst (rot gestrichelt)" : "Spazierwege ohne sichere Zuordnung");
      }
      if (!road && !foot) labels.push("Originalspur sichtbar");
      status.textContent = "Standorttagebuch · " + labels.join(" · ");
      focus.hidden = !road && !foot;
      focus.onclick = () => {
        if (foot?.walk) map.fitBounds(foot.walk, {padding: [24, 24], maxZoom: 18, animate: false});
        else if (foot) map.setView(foot.point, Math.max(18, map.getZoom()), {animate: false});
        else if (road) map.fitBounds(road, {padding: [24, 24], maxZoom: 18, animate: false});
      };
    }
    // Register after every source so feedback reflects the newly drawn layers.
    pathMode.addEventListener("change", describe);
    describe();
  }

  if (editableGaps.length) {
    document.getElementById("timeline-source-gap").hidden = false;
    document.getElementById("timeline-road-info").hidden = false;
  }
  window.enableTimelineWaypoints?.(map, editableGaps, pathMode, diaryTrack, {
    overlay: sourcePane("diary"), marker: sourcePane("diary", "marker"),
    shadow: sourcePane("diary", "shadow"), tooltip: sourcePane("diary", "tooltip"),
  }, () => {
    if (!sourceVisible("diary")) toggles.get("diary").click();
  });
  window.enableTimelineRoutingComparison?.(map, pathMode, unwrapLine, sourceVisible("diary"));
  if (editableGaps.some(({gap}) => gap.waypoints.length)) fitPoints();
  L.control.scale({imperial: false}).addTo(map);
  const panel = document.getElementById("timeline-map-panel");
  if (visibility) {
    const reflectDiary = () => panel.classList.toggle("map-diary-hidden", !sourceVisible("diary"));
    reflectDiary();
    const status = visibility.querySelector(".timeline-source-message");
    for (const [source, input] of toggles) {
      input.addEventListener("change", () => {
        if (source === "diary" && !input.checked && (pathMode?.disabled ||
            document.querySelector("#timeline-waypoint-editor:not([hidden])"))) {
          input.checked = true;
          status.textContent = "Beende zuerst die Wegpunktbearbeitung.";
          return;
        }
        status.textContent = "";
        const visible = input.checked;
        preferences.set(source, visible);
        try {
          localStorage.setItem(key, JSON.stringify(Object.fromEntries(preferences)));
        } catch { /* The layer still changes when storage is disabled. */ }
        map.closePopup();
        container.querySelectorAll(".timeline-source-layer-" + source).forEach((pane) => { pane.hidden = !visible; });
        reflectDiary();
        map.fire("timelinesourcevisibility", {source, visible});
      });
    }
    visibility.hidden = false;
  }
  const dialog = document.getElementById("timeline-map-dialog");
  const expand = document.getElementById("timeline-map-expand");
  if (dialog?.showModal && panel && expand) {
    // Reuse the map and editor so an unsaved waypoint survives either transition.
    const resize = () => map.invalidateSize({animate: false});
    const updateSize = (expanded) => {
      expand.textContent = expanded ? "Verkleinern" : "Karte vergrößern";
      expand.setAttribute("aria-expanded", String(expanded));
      resize();
      expand.focus({preventScroll: true});
    };
    expand.addEventListener("click", () => {
      if (dialog.open) {
        dialog.close();
        return;
      }
      dialog.append(panel);
      dialog.showModal();
      dialog.scrollTop = 0;
      updateSize(true);
    });
    dialog.addEventListener("close", () => {
      dialog.after(panel);
      updateSize(false);
    });
    if (window.ResizeObserver) new ResizeObserver(resize).observe(container);
    expand.hidden = false;
  }
  const reset = document.getElementById("timeline-map-reset");
  reset.addEventListener("click", fitPoints);
  reset.hidden = false;
  const toggle = document.getElementById("timeline-map-tiles");
  window.enableOptionalMapBackground(map, toggle, document.getElementById("timeline-map-status"));
  const router = document.getElementById("timeline-diary-router");
  if (router) {
    const showHint = () => {
      document.getElementById("timeline-router-hint").hidden = pathMode.value !== "original";
    };
    pathMode.addEventListener("change", showHint);
    showHint();
    const key = "rainer.timeline.router-view:" + router.dataset.viewportKey;
    router.addEventListener("submit", (event) => {
      if (pathMode?.disabled || pathMode?.dataset.comparing ||
          document.querySelector("#timeline-waypoint-editor:not([hidden])")) {
        event.preventDefault();
        return;
      }
      try {
        const {lat, lng} = map.getCenter();
        sessionStorage.setItem(key, JSON.stringify([lat, lng, map.getZoom()]));
      } catch {
        // The form still works when storage is disabled.
      }
    });
    try {
      const saved = sessionStorage.getItem(key);
      sessionStorage.removeItem(key);
      if (saved && location.hash === "#timeline-map-panel") {
        const [lat, lng, zoom] = JSON.parse(saved);
        if ([lat, lng, zoom].every(Number.isFinite)) {
          map.setView([lat, lng], zoom, {animate: false});
          router.querySelector('[aria-pressed="true"]')?.focus({preventScroll: true});
        }
      }
    } catch {
      // Use the ordinary map extent if a previous view could not be restored.
    }
  }
})();
