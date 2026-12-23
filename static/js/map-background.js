(() => {
  const satelliteYear = 2025;
  // Esri World Imagery über die ArcGIS Location Platform; zählt als Basiskarten-Kacheln.
  const esriService = "https://ibasemaps-api.arcgis.com/arcgis/rest/services/World_Imagery/MapServer";
  const esriAttribution = (sources) => 'Powered by <a href="https://www.esri.com">Esri</a> | Quellen: '
    + sources.replace(/[&<>"]/g, (character) => `&#${character.charCodeAt(0)};`);
  // One counter per page, including pages with several independent maps.
  // Count starts even if the browser serves a cached tile or cancels a load.
  let pending = 0;
  let timer;
  const flushUsage = () => {
    if (!pending) return;
    clearTimeout(timer);
    const count = pending;
    pending = 0;
    const usageUrl = document.querySelector("[data-map-background][data-usage-url]")?.dataset.usageUrl;
    const usageCsrf = document.querySelector('input[name="csrfmiddlewaretoken"]')?.value;
    if (!usageUrl || !usageCsrf) return;
    fetch(usageUrl, {
      method: "POST",
      mode: "same-origin",
      referrerPolicy: "same-origin",
      keepalive: true,
      headers: {"Content-Type": "application/json", "X-CSRFToken": usageCsrf},
      body: JSON.stringify({count}),
    }).catch(() => {}); // Retrying an unconfirmed batch could count it twice.
  };
  window.addEventListener("pagehide", flushUsage);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) flushUsage();
  });
  const esriImagery = (key) => {
    const token = encodeURIComponent(key);
    const layer = L.tileLayer(`${esriService}/tile/{z}/{y}/{x}?token=${token}`, {
      attribution: esriAttribution("Esri und Partner"),
      maxZoom: 19,
      zIndex: 2,
    });
    layer.on("tileloadstart", () => {
      pending += 1;
      if (pending === 1) timer = setTimeout(flushUsage, 1000);
      if (pending === 1000) flushUsage();
    });
    // Esri verlangt die aktuellen Datenquellen aus den Dienst-Metadaten.
    fetch(`${esriService}?f=json&token=${token}`, {mode: "cors", credentials: "omit", referrerPolicy: "strict-origin-when-cross-origin"})
      .then((response) => (response.ok ? response.json() : undefined))
      .then((metadata) => {
        const sources = metadata?.copyrightText?.trim();
        if (!sources) return;
        const previous = layer.options.attribution;
        layer.options.attribution = esriAttribution(sources);
        const map = layer._map;
        if (map?.attributionControl) {
          map.attributionControl.removeAttribution(previous).addAttribution(layer.options.attribution);
        }
      })
      .catch(() => {});
    return layer;
  };

  const backgrounds = {
    map: () => L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-Mitwirkende',
      maxZoom: 19,
      zIndex: 1,
    }),
    // Sentinel-2 cloudless (10 m pro Pixel), CC BY-NC-SA 4.0, nur nicht-kommerziell.
    aerial: (control) => (control.dataset.esriKey ? esriImagery(control.dataset.esriKey) : L.tileLayer(
      `https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-${satelliteYear}_3857/default/g/{z}/{y}/{x}.jpg`,
      {
        attribution: `<a href="https://cloudless.eox.at">EOxCloudless</a> by <a href="https://eox.at">EOX IT Services GmbH</a> `
          + `(Contains modified Copernicus Sentinel data ${satelliteYear})`,
        maxNativeZoom: 15,
        maxZoom: 19,
        zIndex: 2,
      },
    )),
  };

  const readSettings = (key) => {
    try {
      const raw = sessionStorage.getItem(key);
      // Earlier versions stored a single choice. Keep "off" free of tile requests.
      if (raw === "off") return {map: false, aerial: false};
      if (raw === "satellite") return {map: false, aerial: true};
      if (raw === "map" || raw === "on") return {map: true, aerial: false};
      return JSON.parse(raw) ?? undefined;
    } catch {
      return undefined;
    }
  };
  const storeSettings = (key, settings) => {
    try {
      sessionStorage.setItem(key, JSON.stringify(settings));
    } catch {
      // The switches work on this page even when storage is disabled.
    }
  };

  window.enableOptionalMapBackground = (map, control, status) => {
    const toggles = [...control.querySelectorAll("input[type=checkbox]")];
    const opacityField = control.querySelector(".map-background-opacity");
    const opacity = opacityField.querySelector("input[type=range]");
    const opacityText = opacityField.querySelector("output");
    const memoryKey = control.dataset.rememberBackground;
    const stored = memoryKey ? readSettings(memoryKey) : undefined;
    if (stored && typeof stored === "object") {
      toggles.forEach((toggle) => {
        if (typeof stored[toggle.value] === "boolean") toggle.checked = stored[toggle.value];
      });
      if (Number.isFinite(stored.opacity)) opacity.value = stored.opacity;
    }

    const layers = {};
    const failed = new Set();
    const layerFor = (kind) => {
      if (!layers[kind]) {
        layers[kind] = backgrounds[kind](control);
        layers[kind].on("tileerror", () => {
          if (!map.hasLayer(layers[kind])) return;
          failed.add(kind);
          status.textContent = "Ein Teil des Kartenhintergrunds konnte nicht geladen werden.";
          status.hidden = false;
        });
      }
      return layers[kind];
    };
    const isOn = (kind) => toggles.find((toggle) => toggle.value === kind)?.checked ?? false;

    const update = () => {
      const both = isOn("map") && isOn("aerial");
      opacityField.hidden = !both;
      opacityText.textContent = `${opacity.value} %`;
      Object.keys(backgrounds).forEach((kind) => {
        if (isOn(kind)) {
          layerFor(kind).addTo(map);
        } else if (layers[kind]) {
          failed.delete(kind);
          layers[kind].remove();
        }
      });
      status.hidden = failed.size === 0;
      if (layers.aerial) layers.aerial.setOpacity(both ? opacity.value / 100 : 1);
      if (memoryKey) {
        storeSettings(memoryKey, {map: isOn("map"), aerial: isOn("aerial"), opacity: Number(opacity.value)});
      }
    };
    control.addEventListener("change", update);
    opacity.addEventListener("input", update);
    control.hidden = false;
    update();
  };
})();
