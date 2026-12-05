"use strict";

function openTargetDetails() {
  const target = document.getElementById(window.location.hash.slice(1));
  if (target instanceof HTMLDetailsElement) {
    target.open = true;
  }
}

openTargetDetails();
window.addEventListener("hashchange", openTargetDetails);
