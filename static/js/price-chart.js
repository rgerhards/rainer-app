"use strict";

const canvas = document.getElementById("price-chart");
const source = document.getElementById("price-chart-data");

if (canvas && source) {
  const series = JSON.parse(source.textContent);
  const context = canvas.getContext("2d");
  if (context && series.length > 1) {
    const money = new Intl.NumberFormat("de-DE", {
      style: "currency", currency: "EUR", maximumFractionDigits: 2,
    });
    const dateLabel = new Intl.DateTimeFormat("de-DE", {
      day: "2-digit", month: "2-digit", year: "numeric", timeZone: "UTC",
    });
    const times = series.map(({date}) => Date.parse(date));
    const values = series.map(({value}) => value);
    const start = times[0];
    const duration = times.at(-1) - start;
    const min = Math.min(...values);
    const max = Math.max(...values);
    const padding = Math.max((max - min) * .15, .02);
    const lower = min - padding;
    const upper = max + padding;

    const tone = name => getComputedStyle(canvas).getPropertyValue(name).trim();

    function draw() {
      const {width, height} = canvas.getBoundingClientRect();
      const scale = window.devicePixelRatio || 1;
      canvas.width = width * scale;
      canvas.height = height * scale;
      context.scale(scale, scale);
      context.font = "12px system-ui, sans-serif";

      const left = Math.max(50, context.measureText(money.format(upper)).width + 12);
      const right = width - 18;
      const top = 14;
      const bottom = height - 31;
      const x = (time, index) => left + (right - left) * (
        duration ? (time - start) / duration : index / (times.length - 1)
      );
      const y = value => bottom - (bottom - top) * (value - lower) / (upper - lower);
      context.textBaseline = "middle";
      context.textAlign = "right";
      for (let tick = 0; tick <= 4; tick += 1) {
        const value = lower + (upper - lower) * tick / 4;
        const line = y(value);
        context.beginPath();
        context.strokeStyle = tone("--chart-grid");
        context.moveTo(left, line);
        context.lineTo(right, line);
        context.stroke();
        context.fillStyle = tone("--chart-label");
        context.fillText(money.format(value), left - 8, line);
      }

      context.beginPath();
      context.strokeStyle = tone("--chart-series");
      context.lineWidth = 2.5;
      times.forEach((time, index) => {
        context.lineTo(x(time, index), y(values[index]));
      });
      context.stroke();
      context.fillStyle = tone("--chart-series");
      times.forEach((time, index) => {
        context.beginPath();
        context.arc(x(time, index), y(values[index]), 4, 0, 2 * Math.PI);
        context.fill();
      });

      context.fillStyle = tone("--chart-label");
      context.textAlign = "left";
      context.fillText(dateLabel.format(start), left, height - 14);
      if (duration) {
        context.textAlign = "right";
        context.fillText(dateLabel.format(times.at(-1)), right, height - 14);
      }
    }

    canvas.closest("figure").hidden = false;
    new ResizeObserver(draw).observe(canvas);
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", draw);
  }
}
