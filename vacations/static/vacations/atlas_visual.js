(() => {
  function initializeMap(panel) {
    const L = window.L;
    const places = [...panel.querySelectorAll("[data-atlas-map-places] a")].map((link) => ({
      link,
      latitude: Number(link.dataset.lat),
      longitude: Number(link.dataset.lon),
    })).filter(({latitude, longitude}) => Math.abs(latitude) <= 90 && Math.abs(longitude) <= 180);

    if (!places.length) {
      panel.querySelector("[data-atlas-map-empty]").hidden = false;
      return;
    }

    const status = panel.querySelector("[data-atlas-map-status]");
    if (!L) {
      status.textContent = "Die Karte konnte nicht geladen werden.";
      panel.querySelector("[data-atlas-map-options]").hidden = false;
      panel.querySelector("[data-atlas-map-toggle]").hidden = true;
      panel.querySelector("#atlas-map-privacy").hidden = true;
      return;
    }

    const container = panel.querySelector("[data-atlas-map]");
    container.hidden = false;
    const map = L.map(container, {
      attributionControl: false,
      zoomControl: false,
      scrollWheelZoom: false,
      fadeAnimation: false,
      markerZoomAnimation: false,
      zoomAnimation: false,
      minZoom: 0,
      maxZoom: 19,
    });
    L.control.zoom({
      zoomInTitle: "Vergrößern",
      zoomOutTitle: "Verkleinern",
    }).addTo(map);

    const markers = L.featureGroup().addTo(map);
    for (const {link, latitude, longitude} of places) {
      const markerLink = link.cloneNode(true);
      markerLink.className = "atlas-map-pin";
      markerLink.title = link.textContent;
      markerLink.setAttribute("aria-label", link.textContent);
      markerLink.textContent = "";
      L.DomEvent.disableClickPropagation(markerLink);
      markerLink.addEventListener("focus", () => {
        map.panInside([latitude, longitude], {padding: [28, 28], animate: false});
      });
      L.marker([latitude, longitude], {
        keyboard: false,
        interactive: false,
        icon: L.divIcon({
          className: "atlas-map-marker",
          html: markerLink,
          iconSize: [44, 44],
          iconAnchor: [22, 22],
        }),
      }).addTo(markers);
    }
    map.fitBounds(markers.getBounds(), {padding: [30, 30], maxZoom: places.length === 1 ? 7 : 12});

    const toggle = panel.querySelector("[data-atlas-map-toggle]");
    const streets = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap-Mitwirkende</a>',
    });
    const credits = L.control.attribution({prefix: false});
    streets.on("tileerror", () => {
      if (map.hasLayer(streets)) {
        status.textContent = "Der Kartenhintergrund konnte nicht vollständig geladen werden.";
      }
    });
    toggle.addEventListener("click", () => {
      const enabled = !map.hasLayer(streets);
      toggle.setAttribute("aria-pressed", String(enabled));
      status.textContent = "";
      if (enabled) {
        credits.addTo(map);
        streets.addTo(map);
      } else {
        streets.remove();
        credits.remove();
      }
    });
    panel.querySelector("[data-atlas-map-options]").hidden = false;
  }

  const monthLabels = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];

  function drawClimate(canvas, context, values) {
    const {width, height} = canvas.getBoundingClientRect();
    if (width < 100 || height < 60) return;

    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    context.scale(ratio, ratio);

    const style = getComputedStyle(canvas);
    const fontSize = Number.parseFloat(getComputedStyle(document.documentElement).fontSize) * .75;
    context.font = `${fontSize}px ${style.fontFamily}`;
    const step = Math.max(5, Math.ceil((Math.max(...values) - Math.min(...values)) / 25) * 5);
    const minimum = Math.floor(Math.min(...values) / step) * step;
    const maximum = Math.max(minimum + step, Math.ceil(Math.max(...values) / step) * step);
    const left = Math.max(context.measureText(`${minimum}°C`).width, context.measureText(`${maximum}°C`).width) + 10;
    const right = width - context.measureText("Dez").width / 2 - 3;
    if (right <= left) return;
    const top = fontSize;
    const bottom = height - fontSize * 2;
    const x = (month) => left + month * (right - left) / 11;
    const y = (value) => bottom - (value - minimum) * (bottom - top) / (maximum - minimum);

    context.fillStyle = style.getPropertyValue("--chart-label").trim();
    context.textBaseline = "middle";
    context.textAlign = "right";
    for (let value = minimum; value <= maximum; value += step) {
      context.strokeStyle = style.getPropertyValue(value === 0 ? "--chart-zero" : "--chart-grid").trim();
      context.beginPath();
      context.moveTo(left, y(value));
      context.lineTo(right, y(value));
      context.stroke();
      context.fillText(`${value}°C`, left - 6, y(value));
    }
    context.textAlign = "center";
    const labelStep = Math.ceil((context.measureText("Mär").width + 8) * 11 / (right - left));
    monthLabels.forEach((month, index) => {
      if (index % labelStep === 0) context.fillText(month, x(index), height - fontSize);
    });

    const seriesColor = style.getPropertyValue("--chart-series").trim();
    context.strokeStyle = seriesColor;
    context.fillStyle = seriesColor;
    context.lineWidth = 2;
    context.beginPath();
    values.forEach((value, index) => {
      if (index === 0) context.moveTo(x(index), y(value));
      else context.lineTo(x(index), y(value));
    });
    context.stroke();
    values.forEach((value, index) => {
      context.beginPath();
      context.arc(x(index), y(value), 2.5, 0, Math.PI * 2);
      context.fill();
    });
  }

  for (const panel of document.querySelectorAll("[data-atlas-map-panel]")) initializeMap(panel);

  const theme = window.matchMedia("(prefers-color-scheme: dark)");
  for (const figure of document.querySelectorAll("[data-atlas-climate]")) {
    const values = [...figure.querySelectorAll("[data-temperature]")].map((cell) => Number(cell.dataset.temperature));
    if (values.length !== 12 || !values.every(Number.isFinite)) continue;
    const canvas = figure.querySelector("canvas");
    const context = canvas.getContext("2d");
    if (!context) continue;

    canvas.hidden = false;
    const draw = () => drawClimate(canvas, context, values);
    new ResizeObserver(draw).observe(canvas);
    theme.addEventListener("change", draw);
  }
})();
