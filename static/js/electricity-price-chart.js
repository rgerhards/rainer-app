"use strict";

{
  const canvas = document.getElementById("electricity-price-chart");
  const source = document.getElementById("electricity-price-chart-data");
  const context = canvas?.getContext("2d");
  if (source && context) {
    const points = JSON.parse(source.textContent).map(({start, end, value, future}) => ({
      start: Date.parse(start),
      end: Date.parse(end),
      value: Number(value),
      future,
    })).filter(({start, end, value}) => Number.isFinite(start) && end > start && Number.isFinite(value));

    if (points.length) {
      const forecast = Boolean(canvas.dataset.windowStart);
      const start = forecast ? Date.parse(canvas.dataset.windowStart) : points[0].start;
      const end = forecast ? Date.parse(canvas.dataset.windowEnd) : points.at(-1).end;
      const values = points.map(({value}) => value);
      const min = Math.min(...values);
      const max = Math.max(...values);
      const padding = Math.max((max - min) * .1, 1);
      const targetStep = (max - min + 2 * padding) / 4;
      const stepSize = 10 ** Math.floor(Math.log10(targetStep));
      const step = stepSize * [1, 2, 5, 10].find(factor => stepSize * factor >= targetStep);
      const lower = Math.floor((min - padding) / step) * step;
      const upper = Math.ceil((max + padding) / step) * step;
      const timeZone = "Europe/Berlin";
      const axisDate = new Intl.DateTimeFormat("de-DE", {day: "2-digit", month: "2-digit", timeZone});
      const axisTime = new Intl.DateTimeFormat("de-DE", {
        hour: "2-digit", minute: "2-digit", timeZoneName: "short", timeZone,
      });
      const decimal = new Intl.NumberFormat("de-DE", {maximumFractionDigits: 2});

      const tone = name => getComputedStyle(canvas).getPropertyValue(name).trim();

      function draw() {
        const {width, height} = canvas.getBoundingClientRect();
        const scale = window.devicePixelRatio || 1;
        canvas.width = width * scale;
        canvas.height = height * scale;
        context.scale(scale, scale);
        context.font = "12px system-ui, sans-serif";
        const left = Math.max(
          context.measureText(decimal.format(lower)).width,
          context.measureText(decimal.format(upper)).width,
        ) + 13;
        const right = width - 8;
        const top = 14;
        const bottom = height - 46;
        const x = timestamp => left + (right - left) * (timestamp - start) / (end - start);
        const y = value => bottom - (bottom - top) * (value - lower) / (upper - lower);
        context.textBaseline = "middle";
        context.textAlign = "right";
        context.fillStyle = tone("--chart-label");

        if (forecast) {
          let coveredUntil = start;
          context.fillStyle = tone("--chart-band");
          for (const point of points) {
            if (point.start > coveredUntil) {
              context.fillRect(x(coveredUntil), top, x(point.start) - x(coveredUntil), bottom - top);
            }
            coveredUntil = Math.max(coveredUntil, point.end);
          }
          if (coveredUntil < end) {
            context.fillRect(x(coveredUntil), top, x(end) - x(coveredUntil), bottom - top);
          }
          context.fillStyle = tone("--chart-label");
        }

        for (let tick = lower; tick <= upper + step / 100; tick += step) {
          const value = y(tick);
          context.beginPath();
          context.strokeStyle = Math.abs(tick) < step / 100 ? tone("--chart-zero") : tone("--chart-grid");
          context.moveTo(left, value);
          context.lineTo(right, value);
          context.stroke();
          context.fillText(decimal.format(tick), left - 7, value);
        }

        const intervals = Math.max(1, Math.min(5, Math.floor((right - left) / 105)));
        const hour = 60 * 60 * 1000;
        const targetSpacing = (end - start) / intervals;
        const spacing = [1, 2, 3, 4, 6, 8, 12, 24].map(hours => hours * hour)
          .find(duration => duration >= targetSpacing) ?? targetSpacing;
        const ticks = [start];
        // End labels are aligned to the edges, interior labels are centered.
        const labelWidth = Math.max(...[start, end].map(t => context.measureText(axisTime.format(t)).width));
        const margin = 1.5 * labelWidth + 8;
        for (let tick = Math.ceil(start / spacing) * spacing; tick < end; tick += spacing) {
          if (x(tick) - left >= margin && right - x(tick) >= margin) {
            ticks.push(tick);
          }
        }
        ticks.push(end);
        for (const tick of ticks) {
          const tickX = x(tick);
          context.textAlign = tick === start ? "left" : tick === end ? "right" : "center";
          context.fillText(axisDate.format(tick), tickX, height - 29);
          context.fillText(axisTime.format(tick), tickX, height - 12);
        }

        context.lineWidth = 2;
        let previous;
        for (const point of points) {
          if (previous?.end === point.start && previous.future === point.future) {
            context.lineTo(x(point.start), y(point.value));
          } else {
            if (previous) context.stroke();
            context.beginPath();
            context.strokeStyle = point.future ? tone("--chart-forecast") : tone("--chart-series");
            context.setLineDash(point.future ? [5, 3] : []);
            context.moveTo(x(point.start), y(point.value));
          }
          context.lineTo(x(point.end), y(point.value));
          previous = point;
        }
        context.stroke();
      }

      canvas.closest("figure").hidden = false;
      new ResizeObserver(draw).observe(canvas);
      matchMedia("(prefers-color-scheme: dark)").addEventListener("change", draw);
    }
  }
}
