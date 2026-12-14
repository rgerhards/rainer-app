(() => {
  const satelliteYear = 2025;
  const backgrounds = {
    map: () => L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-Mitwirkende',
      maxZoom: 19,
      zIndex: 1,
    }),
    // Sentinel-2 cloudless (10 m pro Pixel), CC BY-NC-SA 4.0, nur nicht-kommerziell.
    aerial: () => L.tileLayer(
      `https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-${satelliteYear}_3857/default/g/{z}/{y}/{x}.jpg`,
      {
        attribution: `<a href="https://cloudless.eox.at">EOxCloudless</a> by <a href="https://eox.at">EOX IT Services GmbH</a> `
          + `(Contains modified Copernicus Sentinel data ${satelliteYear})`,
        maxNativeZoom: 15,
        maxZoom: 19,
        zIndex: 2,
      },
    ),
  };

  const readSettings = (key) => {
    try {
      return JSON.parse(sessionStorage.getItem(key)) ?? undefined;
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
    const layerFor = (kind) => {
      if (!layers[kind]) {
        layers[kind] = backgrounds[kind]();
        layers[kind].on("tileerror", () => {
          if (!map.hasLayer(layers[kind])) return;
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
      if (!isOn("map") && !isOn("aerial")) status.hidden = true;
      Object.keys(backgrounds).forEach((kind) => {
        if (isOn(kind)) {
          layerFor(kind).addTo(map);
        } else if (layers[kind]) {
          layers[kind].remove();
        }
      });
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
