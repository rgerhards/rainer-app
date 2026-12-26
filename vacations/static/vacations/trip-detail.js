(() => {
  const nav = document.querySelector("[data-vacation-trip-tabs]");
  if (!nav) return;

  const tabs = Array.from(nav.querySelectorAll("a[href^='#']"));
  const panels = tabs.map((tab) => document.getElementById(tab.hash.slice(1)));
  const defaultPanel = document.getElementById(nav.dataset.defaultPanel);
  const initialPanel = () => {
    const target = document.getElementById(location.hash.slice(1));
    if (target?.matches("details.trip-group")) target.open = true;
    return panels.find((panel) => target && panel.contains(target)) || defaultPanel;
  };

  let visiblePanel;
  const showPanel = (panel) => {
    if (visiblePanel === panel) return;
    visiblePanel = panel;
    panels.forEach((item, index) => {
      const current = item === panel;
      tabs[index].setAttribute("aria-selected", String(current));
      tabs[index].tabIndex = current ? 0 : -1;
      item.hidden = !current;
    });
    panel.dispatchEvent(new Event("vacation:panel-shown"));
  };

  // Keep the anchor links usable on a page where JavaScript is unavailable.
  nav.setAttribute("role", "tablist");
  tabs.forEach((tab, index) => {
    const panel = panels[index];
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", panel.id);
    panel.setAttribute("role", "tabpanel");
    panel.setAttribute("aria-labelledby", tab.id);
    panel.tabIndex = 0;
    tab.addEventListener("click", (event) => {
      if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
      event.preventDefault();
      if (location.hash !== tab.hash) history.pushState(null, "", tab.hash);
      showPanel(panel);
    });
    tab.addEventListener("keydown", (event) => {
      const target = {
        ArrowLeft: tabs[(index - 1 + tabs.length) % tabs.length],
        ArrowRight: tabs[(index + 1) % tabs.length],
        Home: tabs[0],
        End: tabs[tabs.length - 1],
        " ": tab,
      }[event.key];
      if (!target) return;
      event.preventDefault();
      target.focus();
      target.click();
    });
  });
  window.addEventListener("hashchange", () => {
    const panel = initialPanel();
    showPanel(panel);
    if (panel.id === location.hash.slice(1)) nav.scrollIntoView({block: "start"});
  });
  showPanel(initialPanel());
})();
