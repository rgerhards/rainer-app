"use strict";

{
  const toggle = document.querySelector(".menu-toggle");
  if (toggle) {
    toggle.hidden = false;
    toggle.addEventListener("click", () => {
      toggle.setAttribute("aria-expanded", toggle.getAttribute("aria-expanded") !== "true");
    });
    toggle.closest(".sidebar").addEventListener("keydown", event => {
      if (event.key === "Escape" && toggle.getAttribute("aria-expanded") === "true" && toggle.offsetWidth) {
        toggle.setAttribute("aria-expanded", "false");
        toggle.focus();
      }
    });
  }
}
