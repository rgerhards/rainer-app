"use strict";

{
  const canvas = document.getElementById("gas-storage-chart");
  const source = document.getElementById("gas-storage-chart-data");

  if (canvas && source) {
    const series = JSON.parse(source.textContent);
    const context = canvas.getContext("2d");
    if (context && series.length > 1) {
      const points = series.map(({date, value}) => ({time: Date.parse(date), value}));
      const first = points[0];
      const last = points.at(-1);
      const duration = last.time - first.time;
      const max = Math.max(...points.map(point => point.value));
      const upper = Math.max(100, Math.ceil(max / 10) * 10);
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
      canvas.setAttribute("aria-label", `Der Füllstand lag bei ${valueLabel(first)} und ${valueLabel(last)}.`);

      function draw() {
        const {width, height} = canvas.getBoundingClientRect();
        const scale = window.devicePixelRatio || 1;
        canvas.width = width * scale;
        canvas.height = height * scale;
        context.scale(scale, scale);
        context.font = "12px system-ui, sans-serif";

        const left = Math.ceil(context.measureText(percent.format(upper / 100)).width) + 10;
        const right = width - 6;
        const top = 10;
        const bottom = height - 23;
        const x = time => left + (right - left) * (time - first.time) / duration;
        const y = value => bottom - (bottom - top) * value / upper;

        context.textBaseline = "middle";
        context.textAlign = "right";
        context.strokeStyle = "#dce3db";
        context.fillStyle = "#52635a";
        for (const tick of [0, upper / 2, upper]) {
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
        context.strokeStyle = "#216449";
        context.lineWidth = 2.5;
        context.moveTo(x(first.time), y(first.value));
        points.slice(1).forEach(({time, value}) => context.lineTo(x(time), y(value)));
        context.stroke();
        context.beginPath();
        context.arc(x(last.time), y(last.value), 3, 0, 2 * Math.PI);
        context.fillStyle = "#216449";
        context.fill();
      }

      if (duration > 0) {
        canvas.closest("figure").hidden = false;
        new ResizeObserver(draw).observe(canvas);
      }
    }
  }
}
