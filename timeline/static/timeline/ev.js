(() => {
  const get = id => document.getElementById("ev-" + id);
  const data = get("data");
  const plan = data && JSON.parse(data.textContent);
  const preview = get("alternative-preview");
  const alternatives = preview ? JSON.parse(preview.textContent) : [];
  const map = L.map(get("map"), {preferCanvas: true, minZoom: 4, maxZoom: 19});
  map.attributionControl.setPrefix(false);
  const overview = () => plan
    ? map.fitBounds([plan.route, ...alternatives.map(item => item.route)].flat(),
      {padding: [24, 24], maxZoom: 16, animate: false})
    : map.setView([51.1, 10.1], 6, {animate: false});
  overview();
  window.enableOptionalMapBackground(map, get("tiles"), get("map-status"));
  get("fit").addEventListener("click", overview);
  const picks = Array.from(get("form").querySelectorAll("[data-pick]"));
  const pins = new Map();
  let selected = null;
  const pick = target => {
    selected = target;
    get("map").classList.toggle("ev-pick", Boolean(target));
    for (const button of picks) button.setAttribute("aria-pressed", String(button === target));
    get("pick-status").textContent = target
      ? (target === picks[0] ? "Start" : "Ziel") + " auf der Karte antippen oder mit Escape abbrechen."
      : "";
  };
  picks.forEach(button => button.addEventListener("click", () => {
    pick(selected === button ? null : button);
    if (selected) get("map").scrollIntoView({block: "center"});
  }));
  document.addEventListener("keydown", event => {
    if (selected && event.key === "Escape") pick(null);
  });
  const putPin = (target, position) => {
    pins.get(target)?.remove();
    const label = target === picks[0] ? "Start" : "Ziel";
    pins.set(target, L.marker(position, {title: label, alt: label}).bindTooltip(label).addTo(map));
  };
  map.on("click", ({latlng}) => {
    if (!selected) return;
    const field = document.getElementById(selected.dataset.pick);
    field.value = latlng.lat.toFixed(6) + "," + latlng.lng.toFixed(6);
    putPin(selected, latlng);
    pick(null);
    get("pick-status").textContent = "Punkt übernommen. Bitte die Route neu berechnen.";
  });
  get("form").addEventListener("submit", () => {
    get("pick-status").textContent = "Route und Umwege werden berechnet …";
    get("form").querySelector("[type=submit]").disabled = true;
  });
  document.querySelectorAll("[data-alternative-form]").forEach(form => {
    form.addEventListener("submit", event => {
      if (form.dataset.submitting) {
        event.preventDefault();
        return;
      }
      form.dataset.submitting = "true";
      if (event.submitter?.value.startsWith("alternative-")) {
        const status = document.createElement("p");
        status.setAttribute("role", "status");
        status.textContent = "Alternative und Ladeorte werden berechnet …";
        form.append(status);
      }
    });
  });
  window.addEventListener("pageshow", event => {
    if (event.persisted) window.location.reload();
  });
  if (!plan) return;
  const number = new Intl.NumberFormat("de-DE", {maximumFractionDigits: 1});
  const km = meters => number.format(meters / 1000) + " km";
  const minutes = Math.round(plan.duration_s / 60);
  get("summary").textContent = km(plan.distance_m) + " · ca. " +
    (minutes >= 60 ? Math.floor(minutes / 60) + " Std. " : "") + (minutes % 60) + " Min. ohne Ladestopp";
  for (const {slot, route} of alternatives) {
    L.polyline(route, {weight: 4, color: slot === 1 ? "#9d5328" : "#834292",
      dashArray: "9 7", interactive: false}).addTo(map);
  }
  L.polyline(plan.route, {weight: 8, color: "#fff", interactive: false}).addTo(map);
  L.polyline(plan.route, {weight: 4, color: "#235ba8", interactive: false}).addTo(map);
  putPin(picks[0], plan.route[0]);
  putPin(picks[1], plan.route[plan.route.length - 1]);

  const operators = [...new Set(plan.stops.map(stop => stop.operator))].sort((a,b) => a.localeCompare(b, "de"));
  for (const name of operators) get("operator").add(new Option(name, name));
  const layers = L.layerGroup().addTo(map);
  const text = (tag, content, cls = "") => {
    const node = document.createElement(tag);
    node.textContent = content;
    node.className = cls;
    return node;
  };
  function ratings(points, dc) {
    const grouped = new Map();
    for (const p of points) {
      const power = dc ? p.dc_kw : p.kw;
      const key = "bis " + number.format(power) + " kW";
      grouped.set(key, (grouped.get(key) || 0) + 1);
    }
    return [...grouped].map(([label, count]) => count + " × " + label).join(" · ");
  }
  function cardDetails(stop) {
    if (!stop.cards) return "";
    const details = [];
    if (stop.ewe_go) details.push(stop.ewe_source === "Eigene Angabe" ? "EWE Go · eigene Angabe" : stop.ewe_source);
    const others = stop.cards.filter(card => card.toLowerCase() !== "ewe go");
    if (others.length) details.push("Bestätigt · " + others.join(", "));
    if (stop.excluded_cards.length) details.push("Ausgeschlossen · " + stop.excluded_cards.join(", "));
    if (stop.unknown_cards.length) details.push("Unbekannt · " + stop.unknown_cards.join(", "));
    return details.join(" / ");
  }
  // Enrich a saved plan only on request. The index is scoped to its creation time.
  const roads = new Map();
  const active = () => get("rest").checked || get("near").checked;
  let offset = plan.stops.length ? 0 : null;
  let checking = false;
  let failed = false;
  function roadLabel(stop) {
    const road = roads.get(stop);
    if (!active() || !road) return "";
    const parts = [];
    if (road.rest_area) parts.push("Autobahnraststätte");
    parts.push(road.motorway_m === null ? "Anfahrt ab Autobahn unbekannt"
      : number.format(road.motorway_m) + " m ab Autobahn");
    return parts.join(" · ");
  }
  function roadStatus() {
    get("radius").disabled = !get("near").checked;
    get("road-retry").hidden = !active() || !failed;
    const progress = roads.size + " von " + plan.stops.length + " Ladeorten geprüft.";
    let message = "";
    if (active()) {
      if (failed) message = progress + " Prüfung unterbrochen. Bei geänderter Route die Seite neu laden.";
      else if (offset !== null) message = progress + " Die Liste zeigt bisher bestätigte Treffer.";
      else {
        const unknown = Array.from(roads.values()).filter(r => r.motorway_m === null).length;
        message = progress + (unknown ? " Anfahrt bei " + unknown + " unbekannt." : "");
      }
    }
    get("road-status").textContent = message;
  }
  async function checkRoads() {
    if (checking || !active() || offset === null || failed) return;
    checking = true;
    try {
      while (active() && offset !== null) {
        const body = new URLSearchParams({
          created: plan.created_at, offset,
          csrfmiddlewaretoken: get("form").querySelector("[name=csrfmiddlewaretoken]").value,
        });
        const response = await fetch(get("motorway").dataset.url, {method: "POST", body, mode: "same-origin"});
        if (!response.ok) throw new Error();
        const {results, next} = await response.json();
        if (!Array.isArray(results) || (next !== null &&
            (!Number.isInteger(next) || next <= offset || next > plan.stops.length))) throw new Error();
        const page = new Map();
        for (const point of results) {
          const {index, motorway_m, rest_area} = point;
          if (!Number.isInteger(index) || index < offset || index >= (next ?? plan.stops.length)
              || typeof rest_area !== "boolean" || (motorway_m !== null &&
              (!Number.isInteger(motorway_m) || motorway_m < 0))) throw new Error();
          page.set(plan.stops[index], point);
        }
        if (page.size !== (next ?? plan.stops.length) - offset) throw new Error();
        for (const [stop, point] of page) roads.set(stop, point);
        offset = next;
        if (active()) filter();
      }
    } catch {
      failed = true;
      roadStatus();
    } finally { checking = false; }
  }
  get("road-retry").addEventListener("click", () => {
    failed = false;
    roadStatus();
    checkRoads();
  });
  let matches = [];
  let visible = 0;
  function mapCount() {
    const bounds = map.getBounds();
    const inside = matches.filter(({marker}) => bounds.contains(marker.getLatLng())).length;
    get("in-view").textContent = inside + " von " + matches.length + " Treffern im Kartenausschnitt";
    get("fit-results").disabled = !matches.length;
  }
  map.on("moveend", mapCount);
  get("fit-results").addEventListener("click", () => {
    if (matches.length) map.fitBounds(matches.map(({marker}) => marker.getLatLng()),
      {padding: [24, 24], maxZoom: 16, animate: false});
  });
  function confirmation(stop, content) {
    const url = get("root").dataset.confirm;
    if (!url || !stop.name || !stop.cards) return;
    const box = document.createElement("details");
    box.append(text("summary", "EWE Go an diesem Standort"));
    const select = document.createElement("select");
    select.setAttribute("aria-label", "EWE Go bei " + stop.name);
    for (const [value, label] of [["", "Keine eigene Angabe"], ["yes", "Akzeptiert"], ["no", "Nicht akzeptiert"]]) {
      select.add(new Option(label, value));
    }
    select.value = stop.ewe_override || "";
    const save = text("button", "Merken", "button secondary");
    save.type = "button";
    const status = text("p", "");
    status.setAttribute("role", "status");
    save.addEventListener("click", async () => {
      save.disabled = true;
      const body = new URLSearchParams({
        choice: select.value, index: plan.stops.indexOf(stop), created: plan.created_at,
        csrfmiddlewaretoken: get("form").querySelector("[name=csrfmiddlewaretoken]").value,
      });
      try {
        const response = await fetch(url, {method: "POST", body, mode: "same-origin"});
        if (!response.ok) throw new Error();
        Object.assign(stop, await response.json());
        content.querySelector(".ev-card-status").textContent = cardDetails(stop);
        status.textContent = "Gespeichert. Auf dem Telefon die Fahrt neu laden.";
        const entry = matches.find(item => item.stop === stop);
        if (entry) {
          entry.marker.getPopup().getContent().lastChild.textContent = cardDetails(stop);
          entry.marker.setStyle({fillColor: stop.preferred ? "#a34612" : "#11665b"});
        }
        content.querySelector("h3").textContent = (stop.preferred ? "Favorit · " : "") + stop.operator;
        if (get("ewe").checked || get("preferred").checked) filter();
      } catch {
        status.textContent = "Nicht gespeichert. Bitte Route und Ladekarten prüfen.";
      } finally { save.disabled = false; }
    });
    box.append(select, save, status);
    content.append(box);
  }
  // The list is rebuilt during motorway analysis. Share results and in-flight
  // requests by stop, and only schedule work for rows still on screen.
  const reports = new Map();
  const recent = new Map();
  const pending = new Set();
  let wake;
  function schedule(delay = 200) {
    clearTimeout(wake);
    if (!document.hidden) wake = setTimeout(updateReports, delay);
  }
  function display(report, data) {
    if (!data) {
      report.textContent = "Belegung nicht erreichbar. Neuer Versuch in Kürze.";
      return;
    }
    if (!data.counts) {
      report.textContent = "Keine aktuelle, eindeutige Meldung für diesen Standort.";
      return;
    }
    const time = new Date(data.timestamp).toLocaleString("de-DE");
    const summary = Object.entries(data.counts).map(([label, n]) => n + " " + label).join(" · ");
    report.textContent = summary + " · Datenquelle aktualisiert am " + time + " · " + data.provider + " · ";
    const license = text("a", data.license);
    license.href = data.license === "cc-by/4.0" ? "https://creativecommons.org/licenses/by/4.0/"
      : data.license === "cc-zero" ? "https://creativecommons.org/publicdomain/zero/1.0/"
      : "https://mobidata-bw.de/dataset/e-ladesaulen";
    license.rel = "noreferrer";
    report.append(license);
  }
  async function loadReport(stop) {
    pending.add(stop);
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 20000);
    try {
      const body = new URLSearchParams({
        created: plan.created_at, index: plan.stops.indexOf(stop),
        csrfmiddlewaretoken: get("form").querySelector("[name=csrfmiddlewaretoken]").value,
      });
      const response = await fetch(get("list").dataset.status, {method: "POST", body, mode: "same-origin", signal: controller.signal});
      if (!response.ok) throw new Error();
      const data = await response.json();
      recent.set(stop, {data, expires: Date.now() + 60000});
    } catch {
      recent.set(stop, {data: null, expires: Date.now() + 60000});
    } finally {
      clearTimeout(timeout);
      pending.delete(stop);
      schedule(0);
    }
  }
  function updateReports() {
    if (document.hidden) return;
    let next = Infinity;
    for (const [report, stop] of reports) {
      if (!report.isConnected) continue;
      const result = recent.get(stop);
      if (result && result.expires > Date.now()) {
        if (report.dataset.until !== String(result.expires)) {
          display(report, result.data);
          report.dataset.until = result.expires;
        }
        next = Math.min(next, result.expires);
      } else {
        report.textContent = "Belegung wird abgefragt …";
        if (!pending.has(stop) && pending.size < 2) loadReport(stop);
      }
    }
    if (Number.isFinite(next)) schedule(Math.max(0, next - Date.now()));
  }
  const rowStops = new WeakMap();
  const observer = new IntersectionObserver(entries => {
    for (const entry of entries) {
      const row = entry.target;
      const report = row.querySelector(".ev-occupancy");
      if (entry.isIntersecting && row.isConnected) reports.set(report, rowStops.get(row));
      else reports.delete(report);
    }
    schedule();
  });
  document.addEventListener("visibilitychange", () => schedule(0));
  function showNext() {
    const end = Math.min(visible + 25, matches.length);
    for (; visible < end; visible++) {
      const {stop, marker, power, count} = matches[visible];
      const row = document.createElement("li");
      const content = document.createElement("div");
      content.append(text("h3", (stop.preferred ? "Favorit · " : "") + stop.operator),
        text("p", stop.name),
        text("p", count + (count === 1 ? " Ladepunkt · " : " Ladepunkte · ") + power, "ev-power"),
        text("p", "+" + km(stop.detour_m) + " · +" + Math.ceil(stop.detour_s / 60) + " Min. Umweg"));
      if (roadLabel(stop)) content.append(text("p", roadLabel(stop)));
      const card = cardDetails(stop);
      if (card) content.append(text("p", card, "ev-card-status"));
      const report = text("p", "Belegung wird abgefragt …", "ev-occupancy");
      report.setAttribute("role", "status");
      content.append(report);
      rowStops.set(row, stop);
      observer.observe(row);
      confirmation(stop, content);
      const locate = text("button", "Auf Karte zeigen", "button secondary");
      locate.type = "button";
      locate.addEventListener("click", () => {
        map.setView(marker.getLatLng(), 16, {animate: false});
        marker.openPopup();
        get("map").scrollIntoView({block: "center"});
      });
      row.append(text("span", "km " + number.format(stop.at_m / 1000), "ev-km"), content, locate);
      get("list").append(row);
    }
    get("more").hidden = visible >= matches.length;
  }
  function filter() {
    roadStatus();
    checkRoads();
    observer.disconnect();
    reports.clear();
    layers.clearLayers();
    matches = [];
    visible = 0;
    get("list").replaceChildren();
    const threshold = Number(get("kw").value);
    const operator = get("operator").value;
    for (const stop of plan.stops) {
      if ((operator && stop.operator !== operator) || stop.detour_m > Number(get("detour").value)
          || (get("ewe")?.checked && !stop.ewe_go) || (get("preferred")?.checked && !stop.preferred)) continue;
      const road = roads.get(stop);
      if (get("rest").checked && !road?.rest_area) continue;
      if (get("near").checked && (road?.motorway_m == null || road.motorway_m > Number(get("radius").value))) continue;
      const points = stop.points.filter(p => !threshold || p.dc_kw >= threshold);
      if (points.length < Number(get("min").value)) continue;
      const power = ratings(points, threshold);
      const marker = L.circleMarker([stop.lat, stop.lon], {
        color: "#fff", weight: 2, radius: stop.preferred ? 10 : 8, fillOpacity: 1,
        fillColor: stop.preferred ? "#a34612" : "#11665b",
      }).addTo(layers);
      const popup = document.createElement("div");
      popup.append(text("strong", stop.operator), text("p", stop.name), text("p", power),
        text("p", "+" + km(stop.detour_m) + " Umweg"));
      if (roadLabel(stop)) popup.append(text("p", roadLabel(stop)));
      popup.append(text("p", cardDetails(stop)));
      const live = text("p", "Belegung wird abgefragt …");
      popup.insertBefore(live, popup.lastChild);
      marker.bindPopup(popup);
      marker.on("popupopen", () => {
        reports.set(live, stop);
        schedule(0);
      });
      marker.on("popupclose", () => {
        reports.delete(live);
        schedule();
      });
      matches.push({stop, marker, power, count: points.length});
    }
    get("count").textContent = matches.length
      ? matches.length + " von " + plan.stops.length + " Ladeorten"
      : active() && offset !== null ? "Bisher keine bestätigten Treffer."
      : "Keine passenden Ladeorte. Filter erweitern oder eine andere Route wählen.";
    mapCount();
    showNext();
  }
  get("filters").addEventListener("change", filter);
  get("filters").addEventListener("reset", () => requestAnimationFrame(filter));
  get("more").addEventListener("click", showNext);
  filter();
})();
