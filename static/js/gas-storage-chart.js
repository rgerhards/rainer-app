"use strict";

{
  const canvas = document.getElementById("gas-storage-chart");
  const source = document.getElementById("gas-storage-chart-data");

  if (canvas && source) {
    const points = JSON.parse(source.textContent)
      .map(({date, value}) => ({time: Date.parse(date), value}))
      .filter(({time, value}) => Number.isFinite(time) && Number.isFinite(value));
    const context = canvas.getContext("2d");
    if (context && points.length > 1) {
      const first = points[0];
      const last = points.at(-1);
      const duration = last.time - first.time;
      const values = points.map(({value}) => value);
      const min = Math.min(...values);
      const max = Math.max(...values);
      const lower = Math.max(0, Math.floor(min - 5));
      const upper = Math.ceil(max + 5);
      const ticks = [lower, (lower + upper) / 2, upper];
      const day = 24 * 60 * 60 * 1000;
      const shortDate = new Intl.DateTimeFormat("de-DE", {
        day: "2-digit", month: "2-digit", timeZone: "UTC",
      });
      const fullDate = new Intl.DateTimeFormat("de-DE", {
        day: "2-digit", month: "2-digit", year: "numeric", timeZone: "UTC",
      });
      const percent = new Intl.NumberFormat("de-DE", {
        style: "percent", maximumFractionDigits: 2,
      });
      const valueLabel = point => `${percent.format(point.value / 100)} am ${fullDate.format(point.time)}`;
      canvas.setAttribute(
        "aria-label",
        `Der Füllstand lag bei ${valueLabel(first)} und ${valueLabel(last)}. Im Zeitraum schwankte er zwischen ${percent.format(min / 100)} und ${percent.format(max / 100)}.`
      );

      const tone = name => getComputedStyle(canvas).getPropertyValue(name).trim();

      function draw() {
        const {width, height} = canvas.getBoundingClientRect();
        const scale = window.devicePixelRatio || 1;
        canvas.width = width * scale;
        canvas.height = height * scale;
        context.scale(scale, scale);
        context.font = "12px system-ui, sans-serif";

        const left = Math.ceil(Math.max(...ticks.map(tick => context.measureText(percent.format(tick / 100)).width))) + 10;
        const right = width - 6;
        const top = 10;
        const bottom = height - 23;
        const x = time => left + (right - left) * (time - first.time) / duration;
        const y = value => bottom - (bottom - top) * (value - lower) / (upper - lower);

        context.textBaseline = "middle";
        context.textAlign = "right";
        context.strokeStyle = tone("--chart-grid");
        context.fillStyle = tone("--chart-label");
        for (const tick of ticks) {
          const line = y(tick);
          context.beginPath();
          context.moveTo(left, line);
          context.lineTo(right, line);
          context.stroke();
          context.fillText(percent.format(tick / 100), left - 7, line);
        }

        context.textAlign = "left";
        context.fillText(shortDate.format(first.time), left, height - 8);
        context.textAlign = "right";
        context.fillText(shortDate.format(last.time), right, height - 8);

        context.beginPath();
        context.strokeStyle = tone("--chart-series");
        context.lineWidth = 2.5;
        points.forEach(({time, value}, index) => {
          if (index && time - points[index - 1].time <= day) {
            context.lineTo(x(time), y(value));
          } else {
            context.moveTo(x(time), y(value));
          }
        });
        context.stroke();
        context.fillStyle = tone("--chart-series");
        points.forEach(({time, value}, index) => {
          const isolated = (index === 0 || time - points[index - 1].time > day) &&
            (index === points.length - 1 || points[index + 1].time - time > day);
          if (isolated || index === points.length - 1) {
            context.beginPath();
            context.arc(x(time), y(value), 3, 0, 2 * Math.PI);
            context.fill();
          }
        });
      }

      if (duration > 0) {
        canvas.closest("figure").hidden = false;
        new ResizeObserver(draw).observe(canvas);
        matchMedia("(prefers-color-scheme: dark)").addEventListener("change", draw);
      }
    }
  }
}
