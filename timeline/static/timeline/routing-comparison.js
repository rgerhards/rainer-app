window.enableTimelineRoutingComparison = (map, pathMode, unwrapLine, diaryVisible) => {
  const toggle = document.getElementById("timeline-comparison-toggle");
  if (!toggle || !pathMode) return;

  const panel = document.getElementById("timeline-map-panel");
  const controls = document.getElementById("timeline-comparison-controls");
  const mode = document.getElementById("timeline-comparison-mode");
  const info = document.getElementById("timeline-comparison-info");
  const status = document.getElementById("timeline-comparison-status");
  const stats = document.getElementById("timeline-comparison-stats");
  const legend = document.getElementById("timeline-comparison-legend");
  const retry = document.getElementById("timeline-comparison-retry");
  const styles = {
    valhalla: {color: "#b74300", weight: 5},
    osrm: {color: "#1749ac", weight: 4, dashArray: "10 8"},
  };
  const layers = L.layerGroup().addTo(map);
  const renderer = L.svg({pane: "timelineMatches"});
  const decimal = new Intl.NumberFormat("de-DE", {maximumFractionDigits: 1});
  let priorMode;
  let request;
  let providers;

  function draw() {
    layers.clearLayers();
    if (!providers) return;
    for (const [name, style] of Object.entries(styles)) {
      if (mode.value !== name && mode.value !== "both") continue;
      const {lines} = providers[name];
      if (!lines.length) continue;
      L.polyline(lines.map((line) => unwrapLine(line)), {
        ...style, pane: "timelineMatches", renderer, className: "timeline-comparison-line-" + name,
        interactive: false,
      }).addTo(layers);
    }
  }

  async function load() {
    request?.abort();
    const active = request = new AbortController();
    providers = null;
    retry.hidden = true;
    stats.hidden = legend.hidden = true;
    status.textContent = "Straßenglättungen werden geladen …";
    draw();
    try {
      const response = await fetch(controls.dataset.url, {
        headers: {Accept: "application/json"}, signal: active.signal,
      });
      if (!response.ok || response.redirected) throw new Error();
      const data = await response.json();
      if (active.signal.aborted) return;
      providers = data.providers;
      for (const [name, result] of Object.entries(providers)) {
        const {sections, distance_m, calculation_ms, pending} = result;
        const summary = sections
          ? decimal.format(sections) + (sections === 1 ? " Abschnitt" : " Abschnitte") +
            " · " + decimal.format(distance_m / 1000) + " km"
          : "Keine Straßenglättung";
        const time = Number.isFinite(calculation_ms) ? " · " + decimal.format(calculation_ms / 1000) + " s Rechenzeit" : "";
        document.getElementById("timeline-comparison-" + name).textContent =
          summary + time + (pending ? " · Ergebnis unvollständig" : "");
      }
      draw();
      const incomplete = Object.values(providers).some(({pending}) => pending);
      const notices = [];
      if (incomplete) notices.push("Die Berechnung ist unvollständig.");
      if (data.limited) notices.push("Der Vergleich umfasst einen Ausschnitt der Aufzeichnungen.");
      status.textContent = notices.join(" ");
      retry.hidden = !incomplete;
      stats.hidden = legend.hidden = false;
    } catch {
      if (active.signal.aborted) return;
      providers = null;
      layers.clearLayers();
      status.textContent = "Die Straßenglättungen konnten nicht geladen werden.";
      retry.hidden = false;
    }
  }

  function open() {
    priorMode = pathMode.value;
    pathMode.dataset.comparing = "true";
    pathMode.value = "original";
    pathMode.dispatchEvent(new Event("change"));
    panel.classList.add("is-routing-comparison");
    controls.hidden = info.hidden = false;
    toggle.setAttribute("aria-expanded", "true");
    toggle.textContent = "Vergleich beenden";
    mode.value = "both";
    load();
  }

  function close() {
    request?.abort();
    providers = null;
    layers.clearLayers();
    controls.hidden = info.hidden = true;
    toggle.setAttribute("aria-expanded", "false");
    toggle.textContent = "Glättung vergleichen";
    panel.classList.remove("is-routing-comparison");
    pathMode.value = priorMode;
    delete pathMode.dataset.comparing;
    pathMode.dispatchEvent(new Event("change"));
  }

  mode.addEventListener("change", draw);
  retry.addEventListener("click", load);
  toggle.addEventListener("click", () => controls.hidden ? open() : close());
  map.on("timelinewaypointedit", () => {
    if (!controls.hidden) close();
  });
  map.on("timelinesourcevisibility", ({source, visible}) => {
    if (source === "diary" && !visible && !controls.hidden) close();
  });
  toggle.hidden = false;
  if (diaryVisible && new URLSearchParams(location.search).get("vergleich") === "1") open();
};
