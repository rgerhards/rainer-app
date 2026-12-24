(() => {
  const get = id => document.getElementById("ev-" + id);
  const data = get("data");
  const plan = data && JSON.parse(data.textContent);
  const map = L.map(get("map"), {preferCanvas: true, minZoom: 4, maxZoom: 19});
  map.attributionControl.setPrefix(false);
  const overview = () => plan
    ? map.fitBounds(plan.route, {padding: [24, 24], maxZoom: 16, animate: false})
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
  window.addEventListener("pageshow", event => {
    if (event.persisted) window.location.reload();
  });
  if (!plan) return;
  const number = new Intl.NumberFormat("de-DE", {maximumFractionDigits: 1});
  const km = meters => number.format(meters / 1000) + " km";
  const minutes = Math.round(plan.duration_s / 60);
  get("summary").textContent = km(plan.distance_m) + " · ca. " +
    (minutes >= 60 ? Math.floor(minutes / 60) + " Std. " : "") + (minutes % 60) + " Min. ohne Ladestopp";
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
  let matches = [];
  let visible = 0;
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
      const card = cardDetails(stop);
      if (card) content.append(text("p", card, "ev-card-status"));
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
    layers.clearLayers();
    matches = [];
    visible = 0;
    get("list").replaceChildren();
    const threshold = Number(get("kw").value);
    const operator = get("operator").value;
    for (const stop of plan.stops) {
      if ((operator && stop.operator !== operator) || stop.detour_m > Number(get("detour").value)
          || (get("ewe")?.checked && !stop.ewe_go) || (get("preferred")?.checked && !stop.preferred)) continue;
      const points = stop.points.filter(p => !threshold || p.dc_kw >= threshold);
      if (points.length < Number(get("min").value)) continue;
      const power = ratings(points, threshold);
      const marker = L.circleMarker([stop.lat, stop.lon], {
        color: "#fff", weight: 2, radius: stop.preferred ? 10 : 8, fillOpacity: 1,
        fillColor: stop.preferred ? "#a34612" : "#11665b",
      }).addTo(layers);
      const popup = document.createElement("div");
      popup.append(text("strong", stop.operator), text("p", stop.name), text("p", power),
        text("p", "+" + km(stop.detour_m) + " Umweg"), text("p", cardDetails(stop)));
      marker.bindPopup(popup);
      matches.push({stop, marker, power, count: points.length});
    }
    get("count").textContent = matches.length
      ? matches.length + " von " + plan.stops.length + " Ladeorten"
      : "Keine passenden Ladeorte. Filter erweitern oder eine andere Route wählen.";
    showNext();
  }
  get("filters").addEventListener("change", filter);
  get("filters").addEventListener("reset", () => requestAnimationFrame(filter));
  get("more").addEventListener("click", showNext);
  filter();
})();
