(() => {
  const data = document.querySelector("#travel-world-places");
  if (!data) return;

  const container = data.closest(".travel-world");
  const places = JSON.parse(data.textContent);
  if (!places.length) return;
  const content = container.querySelector("[data-world-content]");
  const svg = content.querySelector("svg");
  const markers = svg.querySelector("[data-world-markers]");
  const controls = [...content.querySelectorAll("[data-world-zoom]")];
  const selection = content.querySelector("[data-world-selection]");
  const links = content.querySelector("[data-world-links]");
  const dialog = container.querySelector("[data-world-dialog]");
  const open = container.querySelector("[data-world-open]");
  const inline = container.querySelector("[data-world-inline]");
  const svgNamespace = "http://www.w3.org/2000/svg";
  const worldWidth = 360;
  const worldHeight = 180;
  const maxZoom = 48;
  let zoom = 1;
  let centerX = worldWidth / 2;
  let centerY = worldHeight / 2;
  let drag = null;

  // Cut the longitude circle in its largest empty gap, including Pacific trips.
  function fitPlaces() {
    const xs = places.map(place => place.lon + 180).sort((a, b) => a - b);
    let gap = xs[0] + worldWidth - xs.at(-1);
    let west = xs[0];
    for (let i = 1; i < xs.length; i++) {
      if (xs[i] - xs[i - 1] > gap) {
        gap = xs[i] - xs[i - 1];
        west = xs[i];
      }
    }
    let south = 90, north = -90;
    for (const {lat} of places) {
      south = Math.min(south, lat);
      north = Math.max(north, lat);
    }
    const span = worldWidth - gap;
    centerX = west + span / 2;
    centerY = 90 - (south + north) / 2;
    // Keep some geographical context even for a single destination.
    scale(worldWidth / Math.max(28, span * 1.18, (north - south) * 2.5));
  }

  function svgNode(name, attributes) {
    const node = document.createElementNS(svgNamespace, name);
    for (const [attribute, value] of Object.entries(attributes)) node.setAttribute(attribute, value);
    return node;
  }

  function clusters(bounds, unit) {
    const cells = new Map();
    const cellSize = (dialog.open ? 46 : 6) * unit;
    for (const place of places) {
      const raw = place.lon + 180;
      const x = raw + worldWidth * Math.round((centerX - raw) / worldWidth);
      const y = 90 - place.lat;
      if (x < bounds.left || x > bounds.right || y < bounds.top || y > bounds.bottom) continue;
      const key = Math.floor(x / cellSize) + ":" + Math.floor(y / cellSize);
      if (!cells.has(key)) cells.set(key, {x: 0, y: 0, count: 0, trips: new Map()});
      const cell = cells.get(key);
      cell.x += x;
      cell.y += y;
      cell.count += 1;
      cell.trips.set(place.id, place);
    }
    return cells.values();
  }

  function showTrips(trips) {
    links.replaceChildren();
    for (const trip of trips) {
      const item = document.createElement("li");
      const link = document.createElement("a");
      link.className = "text-link";
      link.href = trip.url;
      link.textContent = trip.year ? trip.title + " · " + trip.year : trip.title;
      item.append(link);
      links.append(item);
    }
    selection.hidden = false;
  }

  function activateCluster(trips, x, y, keyboard) {
    centerX = x;
    centerY = y;
    zoom = Math.min(maxZoom, zoom * 2);
    draw();
    showTrips(trips);
    if (keyboard) links.querySelector("a")?.focus();
  }

  function draw() {
    const width = worldWidth / zoom;
    const height = worldHeight / zoom;
    centerX = ((centerX % worldWidth) + worldWidth) % worldWidth;
    centerY = Math.max(height / 2, Math.min(worldHeight - height / 2, centerY));
    const left = centerX - width / 2;
    const top = centerY - height / 2;
    svg.setAttribute("viewBox", [left, top, width, height].join(" "));
    controls[0].disabled = zoom === 1;
    controls[1].disabled = zoom === maxZoom;

    const pixels = svg.getBoundingClientRect().width;
    if (!pixels) return;
    const unit = width / pixels;
    const visible = {left, top, right: left + width, bottom: top + height};
    const nodes = [];
    for (const cluster of clusters(visible, unit)) {
      const x = cluster.x / cluster.count;
      const y = cluster.y / cluster.count;
      if (!dialog.open) {
        nodes.push(svgNode("circle", {cx: x, cy: y, r: 3.5 * unit,
          class: "travel-marker-dot", "vector-effect": "non-scaling-stroke"}));
        continue;
      }
      const trips = [...cluster.trips.values()];
      const multiple = trips.length > 1;
      const trip = trips[0];
      const label = multiple ? trips.length + " Reisen anzeigen" : trip.title + (trip.year ? " · " + trip.year : "");
      const marker = svgNode(multiple ? "g" : "a", {
        transform: "translate(" + x + " " + y + ") scale(" + unit + ")",
        class: "travel-world-marker",
        "aria-label": label,
      });
      const tooltip = svgNode("title", {});
      tooltip.textContent = label;
      marker.append(tooltip, svgNode("circle", {class: "travel-marker-target", r: 22}));
      marker.append(svgNode("circle", {class: "travel-marker-dot", r: multiple ? 15 : 6}));
      if (multiple) {
        marker.setAttribute("tabindex", "0");
        marker.setAttribute("role", "button");
        const count = svgNode("text", {y: 1, "aria-hidden": "true"});
        count.textContent = trips.length;
        marker.append(count);
        marker.addEventListener("click", event => activateCluster(trips, x, y, event.detail === 0));
        marker.addEventListener("keydown", event => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            activateCluster(trips, x, y, true);
          }
        });
      } else {
        marker.setAttribute("href", trip.url);
      }
      nodes.push(marker);
    }
    markers.replaceChildren(...nodes);
  }

  function scale(next) {
    zoom = Math.min(maxZoom, Math.max(1, next));
    selection.hidden = true;
    draw();
  }

  controls.forEach(button => button.addEventListener("click", () => {
    const direction = button.dataset.worldZoom;
    if (direction === "fit") {
      fitPlaces();
    } else if (direction === "reset") {
      centerX = worldWidth / 2;
      centerY = worldHeight / 2;
      scale(1);
    } else {
      scale(zoom * (direction === "in" ? 2 : 0.5));
    }
  }));

  svg.addEventListener("keydown", event => {
    if (event.target !== svg) return;
    const shift = 32 / zoom;
    switch (event.key) {
      case "ArrowLeft": centerX -= shift; break;
      case "ArrowRight": centerX += shift; break;
      case "ArrowUp": centerY -= shift; break;
      case "ArrowDown": centerY += shift; break;
      case "+": case "=": scale(zoom * 2); break;
      case "-": scale(zoom * 0.5); break;
      default: return;
    }
    event.preventDefault();
    draw();
  });

  svg.addEventListener("pointerdown", event => {
    if (zoom === 1 || !event.isPrimary || event.button !== 0 || event.target.closest(".travel-world-marker")) return;
    drag = {id: event.pointerId, x: event.clientX, y: event.clientY, centerX, centerY};
    svg.setPointerCapture(event.pointerId);
  });
  svg.addEventListener("pointermove", event => {
    if (drag?.id !== event.pointerId) return;
    const unit = worldWidth / zoom / svg.getBoundingClientRect().width;
    centerX = drag.centerX - (event.clientX - drag.x) * unit;
    centerY = drag.centerY - (event.clientY - drag.y) * unit;
    selection.hidden = true;
    draw();
  });
  svg.addEventListener("lostpointercapture", () => { drag = null; });
  svg.addEventListener("wheel", event => {
    if (!dialog.open || event.ctrlKey || !event.deltaY) return;
    event.preventDefault();
    scale(zoom * (event.deltaY < 0 ? 1.15 : 1 / 1.15));
  }, {passive: false});

  if (typeof dialog.showModal !== "function") return;
  function preview() {
    inline.append(content);
    content.inert = true;
    content.querySelector(".travel-world-tools").hidden = true;
    fitPlaces();
  }
  function enlarge() {
    dialog.querySelector("[data-world-large]").append(content);
    content.inert = false;
    content.querySelector(".travel-world-tools").hidden = false;
    dialog.showModal();
    fitPlaces();
  }
  open.hidden = false;
  open.addEventListener("click", enlarge);
  inline.addEventListener("click", enlarge);
  dialog.addEventListener("close", () => {
    preview();
    open.focus();
  });

  content.hidden = false;
  const fallback = container.querySelector("[data-world-fallback]");
  if (fallback) fallback.hidden = true;
  preview();
  if (typeof ResizeObserver === "function") new ResizeObserver(draw).observe(svg);
})();
