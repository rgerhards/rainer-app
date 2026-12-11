"use strict";

const kind = document.getElementById("archive-chart-kind");
const metric = document.getElementById("archive-chart-metric");
const availableMetrics = JSON.parse(document.getElementById("archive-chart-metrics").textContent);

kind.addEventListener("change", () => {
  const previous = metric.value;
  metric.replaceChildren(...availableMetrics[kind.value].map(([key, label]) => new Option(label, key)));
  if ([...metric.options].some(option => option.value === previous)) metric.value = previous;
});

const svg = document.getElementById("archive-chart-plot");
if (svg) {
  const {labels, hourly, values, average} = JSON.parse(document.getElementById("archive-chart-data").textContent);
  const numbers = [...values, ...average].filter(value => value !== null);
  const smallest = Math.min(...numbers);
  const largest = Math.max(...numbers);
  const margin = Math.max((largest - smallest) * 0.1, largest === smallest ? largest * 0.05 : 0, 0.002);
  const min = Math.max(0, smallest - margin);
  const max = largest + margin;
  const formatNumber = new Intl.NumberFormat("de-DE", {maximumFractionDigits: 3});

  function element(tag, attributes, label) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
    if (label !== undefined) node.textContent = label;
    return node;
  }

  function formatDate(label) {
    const day = label.slice(8, 10);
    const month = label.slice(5, 7);
    return hourly ? `${day}.${month}. ${label.slice(11, 16)}` : `${day}.${month}.`;
  }

  function redraw() {
    const width = svg.clientWidth;
    const height = svg.clientHeight;
    if (!width || !height) return;
    const ticks = Array.from({length: 5}, (_, index) => min + index * (max - min) / 4);
    const labelLength = Math.max(...ticks.map(value => formatNumber.format(value).length));
    const left = Math.min(labelLength * 8 + 8, width / 3);
    const right = width - 8;
    const top = 14;
    const bottom = height - 27;
    const x = index => labels.length === 1 ? (left + right) / 2 : left + index / (labels.length - 1) * (right - left);
    const y = value => bottom - (value - min) / (max - min) * (bottom - top);
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    svg.replaceChildren();

    for (const value of ticks) {
      svg.append(
        element("line", {x1: left, x2: right, y1: y(value), y2: y(value), class: "archive-chart-grid"}),
        element("text", {x: left - 6, y: y(value) + 4, "text-anchor": "end", class: "archive-chart-axis-label"}, formatNumber.format(value)),
      );
    }

    const spacing = hourly ? 100 : 60;
    const tickCount = Math.min(labels.length, Math.max(2, Math.floor((right - left) / spacing)));
    for (let tick = 0; tick < tickCount; tick += 1) {
      const index = tickCount === 1 ? 0 : Math.round(tick * (labels.length - 1) / (tickCount - 1));
      const anchor = tickCount === 1 ? "middle" : tick === 0 ? "start" : tick === tickCount - 1 ? "end" : "middle";
      svg.append(element("text", {
        x: x(index), y: height - 8, "text-anchor": anchor, class: "archive-chart-axis-label",
      }, formatDate(labels[index])));
    }

    function drawSeries(series, averageSeries = false) {
      let path = "";
      const markers = [];
      const style = averageSeries ? " archive-chart-average-line" : "";
      series.forEach((value, index) => {
        if (value === null) return;
        const hasPrevious = index > 0 && series[index - 1] !== null;
        const hasNext = index < series.length - 1 && series[index + 1] !== null;
        if (!hasPrevious && !hasNext) {
          markers.push(element("circle", {
            cx: x(index), cy: y(value), r: 3, class: "archive-chart-marker" + style,
          }));
        } else {
          path += `${hasPrevious ? "L" : "M"}${x(index)},${y(value)}`;
        }
      });
      if (path) svg.append(element("path", {d: path, class: "archive-chart-line" + style}));
      svg.append(...markers);
    }

    drawSeries(values);
    drawSeries(average, true);
  }

  svg.removeAttribute("hidden");
  redraw();
  new ResizeObserver(redraw).observe(svg);
}
