(() => {
  const chart = document.querySelector(".timeline-rest-chart");
  if (!chart) return;
  for (const interval of chart.querySelectorAll("[data-offset][data-width]")) {
    interval.style.insetInlineStart = interval.dataset.offset + "%";
    interval.style.inlineSize = interval.dataset.width + "%";
  }
  chart.hidden = false;
})();
