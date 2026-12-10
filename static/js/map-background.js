window.enableOptionalMapBackground = (map, toggle, status) => {
  const tiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-Mitwirkende',
    maxZoom: 19,
  });
  tiles.on("tileerror", () => {
    if (!toggle.checked) return;
    status.textContent = "Ein Teil des Kartenhintergrunds konnte nicht geladen werden.";
    status.hidden = false;
  });
  const updateBackground = () => {
    if (toggle.checked) {
      tiles.addTo(map);
    } else {
      tiles.remove();
      status.hidden = true;
    }
  };
  toggle.addEventListener("change", updateBackground);
  toggle.labels[0].hidden = false;
  updateBackground();
};
