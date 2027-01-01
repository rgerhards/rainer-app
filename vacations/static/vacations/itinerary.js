(() => {
  const byId = id => document.getElementById(id);
  const field = name => byId("id_" + name);
  const flight = field("flight");
  function mode() {
    for (const dir of ["arrival", "departure"]) {
      field(dir + "_flight_number").parentElement.hidden = flight.value !== "True";
    }
  }
  flight.addEventListener("change", mode);
  mode();
  const openSection = () => {
    const target = byId(location.hash.slice(1));
    if (target instanceof HTMLDetailsElement) target.open = true;
  };
  window.addEventListener("hashchange", openSection);
  openSection();
  function setPlace(lat, lon) {
    field("latitude").value = lat;
    field("longitude").value = lon;
    byId("station").open = true;
    field("title").focus();
    byId("station").scrollIntoView();
  }
  const ideas = document.querySelectorAll("[data-idea]");
  for (const btn of ideas) btn.onclick = () => {
    field("title").value = btn.dataset.idea;
    field("link").value = btn.dataset.source;
    setPlace(btn.dataset.lat, btn.dataset.lon);
  };
  if (!window.L) return;
  const map = L.map("journey-map", {maxZoom:19}).setView([49,10], 5);
  const bounds = L.latLngBounds([]);
  const legs = [];
  const stops = byId("route").children;
  let prev;
  for (const [index, node] of [...stops].entries()) {
    const {id, lat, lon} = node.dataset;
    if (!lat || !lon) { prev = null; continue; }
    const point = [Number(lat), Number(lon)];
    bounds.extend(point);
    if (prev && prev.id === node.dataset.from) {
      const fallback = L.polyline([prev.point, point], {
        color:"#805729", weight:3, dashArray:"7 6", interactive:false,
      }).addTo(map);
      legs.push({start:prev, fallback, id, url:node.dataset.url});
    }
    prev = {point, id, title:node.textContent};
    const icon = L.divIcon({className:"pin", html:String(index+1), iconSize:[30,30]});
    const marker = L.marker(point, {icon,title:node.textContent}).addTo(map);
    const label = document.createElement("span");
    label.textContent = node.textContent;
    marker.bindPopup(label);
    const row = byId("stop-" + id);
    const select = () => {
      document.querySelectorAll(".schedule .selected").forEach(el => el.classList.remove("selected"));
      row.classList.add("selected");
    };
    marker.on("click", () => { select(); row.scrollIntoView({block:"nearest"}); });
    row.querySelector("button").onclick = () => {
      select();
      map.setView(point, Math.max(map.getZoom(), 10));
      marker.openPopup();
      byId("journey-map").scrollIntoView({block:"nearest"});
    };
  }
  if (!location.search.includes("since=") && !location.search.includes("until=")) {
    for (const btn of ideas) {
      const {lat,lon,idea} = btn.dataset;
      if (!lat || !lon) continue;
      const pos = [Number(lat),Number(lon)];
      bounds.extend(pos);
      const link = document.createElement("button");
      link.textContent = idea + " als Station übernehmen";
      link.onclick = () => btn.click();
      L.circleMarker(pos,{radius:8,color:"#99520a",fillOpacity:.8}).addTo(map).bindPopup(link);
    }
  }
  if (bounds.isValid()) map.fitBounds(bounds,{padding:[28,28],maxZoom:12});
  window.enableOptionalMapBackground(map, document.querySelector("[data-map-background]"), byId("map-hint"));
  const summary = byId("road-summary");
  const distance = new Intl.NumberFormat("de-DE", {maximumFractionDigits:1});
  function describe(meters, seconds) {
    const mins = Math.round(seconds / 60);
    const hours = Math.floor(mins / 60);
    return distance.format(meters / 1000) + " km · " +
      (hours ? hours + " Std. " : "") + (mins % 60) + " Min.";
  }

  let meters = 0, seconds = 0, missing = 0, moved = false;
  map.on("movestart", () => { moved = true; });
  async function drawLeg({start, fallback, id, url}) {
    const note = document.createElement("small");
    note.style.display = "block";
    byId("stop-" + id).querySelector(".locate").after(note);
    let route;
    try {
      const response = await fetch(url, {mode:"same-origin", redirect:"error"});
      if (response.ok) route = await response.json();
    } catch {
      // Keep the itinerary readable while offline.
    }
    const road = route?.points?.length >= 2;
    if (road) {
      fallback.remove();
      const line = L.polyline(route.points, {color:"#095a91", weight:4, interactive:false}).addTo(map);
      bounds.extend(line.getBounds());
      meters += route.meters;
      seconds += route.seconds;
    } else {
      missing++;
    }
    note.textContent = "Ab " + start.title + " · " +
      (road ? describe(route.meters,route.seconds) : "Nur Luftlinie");
  }
  async function routes() {
    if (!legs.length) {
      summary.textContent = "Für eine Autoroute zwei aufeinanderfolgende Stationen auf der Karte setzen.";
      return;
    }
    summary.textContent = "Autoroute wird berechnet …";
    for (const leg of legs) await drawLeg(leg);
    if (!moved && bounds.isValid()) map.fitBounds(bounds,{padding:[28,28],maxZoom:12});
    summary.textContent = (missing === legs.length ? "Keine Autoroute verfügbar." :
      (missing || legs.length < stops.length - 1 ? "Berechnete Teilstrecken" : "Autoroute") + " · " + describe(meters,seconds)) +
      (missing ? " Gestrichelt bedeutet Luftlinie ohne Fahrzeit." : "");
  }
  routes();
  map.on("click", e => setPlace(e.latlng.lat.toFixed(6), e.latlng.wrap().lng.toFixed(6)));
})();
