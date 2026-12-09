window.enableOptionalMapBackground = (map, toggle, status) => {
  let tiles = null;
  const removeBackground = () => {
    if (tiles) {
      tiles.remove();
      tiles = null;
    }
    toggle.setAttribute("aria-pressed", "false");
    status.hidden = true;
  };
  toggle.addEventListener("click", () => {
    if (tiles) {
      removeBackground();
      return;
    }
    tiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-Mitwirkende',
      maxZoom: 19,
    });
    tiles.on("tileerror", () => {
      status.textContent = "Ein Teil des Kartenhintergrunds konnte nicht geladen werden.";
      status.hidden = false;
    });
    tiles.addTo(map);
    toggle.setAttribute("aria-pressed", "true");
  });
  window.addEventListener("pagehide", removeBackground);
  toggle.hidden = false;
};
