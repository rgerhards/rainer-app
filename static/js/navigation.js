"use strict";

{
  const toggle = document.querySelector(".menu-toggle");
  if (toggle) {
    const shell = toggle.closest(".shell");
    const navigation = document.querySelector("#navigation");
    const mobileNavigation = shell.querySelector(".mobile-navigation");
    const mobileToggle = mobileNavigation?.querySelector(".mobile-menu-toggle");
    const toggles = mobileToggle ? [toggle, mobileToggle] : [toggle];
    let opener;

    function setMenuOpen(open) {
      for (const button of toggles) {
        button.setAttribute("aria-expanded", String(open));
      }
    }

    toggle.hidden = false;
    if (mobileNavigation) {
      mobileNavigation.hidden = false;
      shell.classList.add("navigation-ready");
    }
    for (const button of toggles) {
      button.addEventListener("click", () => {
        const open = button.getAttribute("aria-expanded") !== "true";
        setMenuOpen(open);
        if (open) {
          opener = button;
          (navigation.querySelector("[aria-current]") || navigation.querySelector("a"))?.focus();
        }
      });
    }
    shell.addEventListener("keydown", event => {
      if (event.key === "Escape" && opener?.offsetWidth && opener.getAttribute("aria-expanded") === "true") {
        setMenuOpen(false);
        opener.focus();
        event.preventDefault();
      }
    });
    matchMedia("(max-width: 900px)").addEventListener("change", () => setMenuOpen(false));
  }
}


document.addEventListener("click", event => {
  for (const menu of document.querySelectorAll("details.section-tools[open]")) {
    if (!menu.contains(event.target) || event.target.closest("a")) menu.open = false;
  }
});
document.addEventListener("keydown", event => {
  if (event.key !== "Escape") return;
  const menu = document.querySelector("details.section-tools[open]");
  if (menu) {
    menu.open = false;
    menu.querySelector("summary").focus();
  }
});
