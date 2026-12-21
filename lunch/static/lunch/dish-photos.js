"use strict";

{
  const viewer = document.querySelector(".dish-photo-viewer");
  if (viewer && viewer.showModal) {
    const image = viewer.querySelector("img");
    viewer.querySelector("button").addEventListener("click", () => viewer.close());
    for (const link of document.querySelectorAll(".dish-meal-photos a")) {
      link.addEventListener("click", event => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
        event.preventDefault();
        image.alt = "Mittagessen vom " + link.querySelector("time").textContent;
        image.src = link.href;
        viewer.showModal();
      });
    }
  }
}
