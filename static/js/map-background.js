(() => {
  const satelliteYear = 2025;
  const backgrounds = {
    map: () => L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-Mitwirkende',
      maxZoom: 19,
    }),
    // Sentinel-2 cloudless (10 m pro Pixel), CC BY-NC-SA 4.0, nur nicht-kommerziell.
    satellite: () => L.tileLayer(
      `https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-${satelliteYear}_3857/default/g/{z}/{y}/{x}.jpg`,
      {
        attribution: `<a href="https://cloudless.eox.at">EOxCloudless</a> by <a href="https://eox.at">EOX IT Services GmbH</a> `
          + `(Contains modified Copernicus Sentinel data ${satelliteYear})`,
        maxNativeZoom: 15,
        maxZoom: 19,
      },
    ),
  };

  const rememberedChoice = (key) => {
    try {
      return sessionStorage.getItem(key);
    } catch {
      return null;
    }
  };
  const rememberChoice = (key, value) => {
    try {
      sessionStorage.setItem(key, value);
    } catch {
      // The switch works on this page even when storage is disabled.
    }
  };

  window.enableOptionalMapBackground = (map, control, status) => {
    const options = [...control.querySelectorAll("input[type=radio]")];
    const memoryKey = control.dataset.rememberBackground;
    if (memoryKey) {
      const stored = rememberedChoice(memoryKey);
      const option = options.find((input) => input.value === stored);
      if (option) option.checked = true;
    }
    const layers = {};
    let shown;
    const layerFor = (choice) => {
      if (!layers[choice]) {
        layers[choice] = backgrounds[choice]();
        layers[choice].on("tileerror", () => {
          if (shown !== layers[choice]) return;
          status.textContent = "Ein Teil des Kartenhintergrunds konnte nicht geladen werden.";
          status.hidden = false;
        });
      }
      return layers[choice];
    };
    const updateBackground = () => {
      const choice = options.find((input) => input.checked)?.value ?? "off";
      shown?.remove();
      status.hidden = true;
      shown = backgrounds[choice] ? layerFor(choice).addTo(map) : undefined;
      if (shown) shown.bringToBack();
    };
    control.addEventListener("change", () => {
      updateBackground();
      const choice = options.find((input) => input.checked);
      if (memoryKey && choice) rememberChoice(memoryKey, choice.value);
    });
    control.hidden = false;
    updateBackground();
  };
})();
