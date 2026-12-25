"use strict";

{
  const chart = document.getElementById("water-chart");
  const canvas = chart?.querySelector("canvas");
  const context = canvas?.getContext("2d");
  if (context) {
    const DAY = 86_400_000;
    const data = JSON.parse(document.getElementById("water-chart-data").textContent);
    const start = Date.parse(data.start);
    const span = Date.parse(data.end) + DAY - start;
    const days = data.days.map((entry, index) => ({...entry, at: start + index * DAY}));
    const readings = data.readings.map(entry => ({
      at: Date.parse(entry.date) + entry.fraction * DAY,
      value: entry.value,
      meter: entry.meter,
      extras: entry.extras,
    }));
    const output = document.getElementById("water-reading");
    const cap = document.getElementById("water-cap");
    const limitText = document.getElementById("water-limit");
    const format = digits => new Intl.NumberFormat("de-DE", {maximumFractionDigits: digits});
    const whole = format(0);
    const meter = format(3);
    const dateFormat = options => new Intl.DateTimeFormat("de-DE", {...options, timeZone: "UTC"});
    const shortDate = dateFormat({day: "2-digit", month: "2-digit"});
    const monthDate = dateFormat({month: "short", year: "2-digit"});
    const fullDate = dateFormat({weekday: "short", day: "2-digit", month: "2-digit", year: "numeric"});
    let bins = [];
    let plot;
    let focus = null;
    let frame;

    const tone = name => getComputedStyle(chart).getPropertyValue(name).trim();

    function mean(entries) {
      const values = entries.map(entry => entry.litres).filter(value => value !== null);
      return values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null;
    }

    // Sehr schmale Balken wären nicht lesbar. Lange Zeiträume zeigen Mittel über mehrere Tage.
    function group(width) {
      const size = [1, 7, 30].find(length => width * length / days.length >= 1.3) ?? 90;
      const result = [];
      for (let index = 0; index < days.length; index += size) {
        const part = days.slice(index, index + size);
        result.push({
          at: part[0].at,
          end: part[part.length - 1].at + DAY,
          litres: mean(part),
          averaged: size === 1 && part[0].averaged,
        });
      }
      return {size, result};
    }

    function scale(values, fromZero, minimumSpan) {
      let low = fromZero ? 0 : Math.min(...values);
      let high = Math.max(...values, low);
      if (high - low < minimumSpan) high = low + minimumSpan;
      const rough = (high - low) / 3;
      const power = 10 ** Math.floor(Math.log10(rough));
      const step = [1, 2, 5, 10].find(factor => factor * power >= rough) * power;
      low = Math.floor(low / step) * step;
      high = Math.ceil(high / step) * step;
      return {low, high, step, count: Math.round((high - low) / step)};
    }

    function panel(title, unit, color, top, bottom, axis, left, right) {
      const y = value => bottom - (bottom - top) * (value - axis.low) / (axis.high - axis.low);
      context.fillStyle = color;
      context.fillRect(0, top - 27, 10, 10);
      context.fillStyle = tone("--ink");
      context.textAlign = "left";
      context.textBaseline = "middle";
      context.fillText(`${title} in ${unit}`, 16, top - 22);
      context.fillStyle = tone("--chart-label");
      context.lineWidth = 1;
      context.textAlign = "right";
      for (let index = 0; index <= axis.count; index++) {
        const value = axis.low + index * axis.step;
        context.strokeStyle = tone(value === 0 ? "--chart-zero" : "--chart-grid");
        context.beginPath();
        context.moveTo(left, y(value));
        context.lineTo(right, y(value));
        context.stroke();
        context.fillText(meter.format(value), left - 7, y(value));
      }
      return y;
    }

    function line(points, color, y) {
      context.strokeStyle = color;
      context.lineWidth = 2;
      context.lineJoin = "round";
      context.beginPath();
      let previous = null;
      for (const point of points) {
        if (previous === null || point.meter !== previous.meter || point.value < previous.value) context.moveTo(plot.x(point.at), y(point.value));
        else context.lineTo(plot.x(point.at), y(point.value));
        previous = point;
      }
      context.stroke();
      if (points.length <= 60) points.forEach(point => dot(point, color, y));
    }

    function dot(point, color, y) {
      context.fillStyle = color;
      context.beginPath();
      context.arc(plot.x(point.at), y(point.value), 2.5, 0, Math.PI * 2);
      context.fill();
    }

    function draw() {
      const {width, height} = canvas.getBoundingClientRect();
      if (width < 90) return;
      const ratio = window.devicePixelRatio || 1;
      canvas.width = width * ratio;
      canvas.height = height * ratio;
      context.scale(ratio, ratio);
      context.font = "12px system-ui, sans-serif";

      const meterAxis = readings.length ? scale(readings.map(reading => reading.value), false, 0.01) : null;
      // Einzelne Tage erreichen die höchsten Werte, auch wenn das Diagramm Mittel zeigt.
      const useAxis = scale([...days.map(day => day.litres ?? 0), 1], true, 1);
      const labels = [useAxis, meterAxis].filter(Boolean).flatMap(axis => [axis.low, axis.high, axis.low + axis.step]);
      const left = Math.max(38, ...labels.map(value => context.measureText(meter.format(value)).width + 10));
      const right = width - 6;
      const grouped = group(right - left);
      const old = focus === null ? null : bins[focus]?.at;
      bins = grouped.result;
      if (old !== null) {
        focus = bins.findIndex(bin => bin.at <= old && old < bin.end);
        describe(bins[focus]);
      }
      plot = {left, right, x: at => left + (right - left) * (at - start) / span};

      const known = bins.map(bin => bin.litres).filter(value => value !== null);
      const useColor = tone("--water-use");
      const title = grouped.size === 1 ? "Tagesverbrauch" : `Tagesverbrauch, Mittel je ${grouped.size} Tage`;
      const bottomEdge = height - 24;
      const useBottom = bottomEdge * 0.6 - 8;
      const positive = known.filter(value => value > 0).sort((a, b) => a - b);
      // Unterer Median, damit ein einzelner Ausreißer auch bei kurzen Reihen nicht dominiert.
      const limit = cap.checked && positive.length
        ? Math.ceil(2 * positive[Math.floor((positive.length - 1) / 2)]) : Infinity;
      const peak = positive.at(-1) ?? 1;
      const hint = peak > limit ? `▲ Über ${meter.format(limit)} l gekappt. Details zeigen den vollen Wert.`
        : cap.checked ? "Keine Spitzen im gewählten Zeitraum." : "";
      if (limitText.textContent !== hint) limitText.textContent = hint;
      const useY = panel(title, "Litern", useColor, 34, useBottom, scale([Math.min(peak, limit)], true, 1), left, right);
      context.fillStyle = useColor;
      for (const bin of bins) {
        if (bin.litres === null) continue;
        const from = plot.x(bin.at);
        const slot = plot.x(bin.end) - from;
        const gap = slot > 6 ? 2 : slot > 3 ? 1 : 0.5;
        const top = useY(Math.min(bin.litres, limit));
        // Der letzte Abschnitt kann aus wenigen Tagen bestehen und schmaler als die Lücke sein.
        const barWidth = Math.max(0.5, Math.min(slot - gap, 36));
        context.globalAlpha = bin.averaged ? 0.6 : 1;
        context.beginPath();
        context.roundRect(from + (slot - barWidth) / 2, top, barWidth, useBottom - top,
          [Math.min(4, barWidth / 2, useBottom - top), Math.min(4, barWidth / 2, useBottom - top), 0, 0]);
        context.fill();
        if (bin.litres > limit) {
          const x = from + slot / 2;
          context.globalAlpha = 1;
          context.beginPath();
          context.moveTo(x - 4, top - 2);
          context.lineTo(x, top - 8);
          context.lineTo(x + 4, top - 2);
          context.fill();
        }
      }
      context.globalAlpha = 1;

      if (meterAxis) {
        const color = tone("--water-meter");
        const meterY = panel("Zählerstand", "m³", color, useBottom + 42, bottomEdge - 4, meterAxis, left, right);
        line(readings, color, meterY);
      }

      const ticks = Math.min(days.length, Math.max(2, Math.floor((right - left) / 80)));
      const formatter = days.length > 300 ? monthDate : shortDate;
      context.fillStyle = tone("--chart-label");
      for (let index = 0; index < ticks; index++) {
        const day = ticks > 1 ? Math.round((days.length - 1) * index / (ticks - 1)) : 0;
        context.textAlign = index ? (index === ticks - 1 ? "right" : "center") : "left";
        const x = index ? (index === ticks - 1 ? right : plot.x(days[day].at + DAY / 2)) : left;
        context.fillText(formatter.format(days[day].at), x, height - 8);
      }

      if (focus !== null && focus >= 0) {
        const x = plot.x((bins[focus].at + bins[focus].end) / 2);
        context.strokeStyle = tone("--chart-label");
        context.lineWidth = 1;
        context.beginPath();
        context.moveTo(x, 34);
        context.lineTo(x, bottomEdge - 4);
        context.stroke();
      }
    }

    function redraw() {
      frame ??= requestAnimationFrame(() => {
        frame = null;
        draw();
      });
    }

    function describe(bin) {
      if (!bin) {
        output.textContent = "";
      } else {
        const single = bin.end - bin.at === DAY;
        const parts = [single ? fullDate.format(bin.at) : `${fullDate.format(bin.at)} – ${fullDate.format(bin.end - DAY)}`];
        parts.push(bin.litres === null ? "Verbrauch nicht berechenbar"
          : `${whole.format(bin.litres)} l${single ? "" : " pro Tag"}${bin.averaged ? " (Mittel über Tage ohne Ablesung)" : ""}`);
        const reading = readings.findLast(entry => entry.at < bin.end);
        if (reading) parts.push(`Zähler ${meter.format(reading.value)} m³`);
        const extras = new Set(readings.filter(entry => bin.at <= entry.at && entry.at < bin.end).flatMap(entry => entry.extras));
        if (extras.size) parts.push(`Zusatzverbraucher: ${[...extras].join(", ")}`);
        const text = parts.join(" · ");
        if (output.textContent !== text) output.textContent = text;
      }
    }

    function select(index) {
      if (index === focus) return;
      focus = index;
      describe(bins[index]);
      redraw();
    }

    function pick(event) {
      if (!plot) return;
      const x = event.clientX - canvas.getBoundingClientRect().left;
      const at = start + (x - plot.left) / (plot.right - plot.left) * span;
      const index = bins.findIndex(bin => at < bin.end);
      select(index < 0 ? bins.length - 1 : index);
    }

    canvas.addEventListener("pointermove", pick);
    canvas.addEventListener("pointerdown", pick);
    canvas.addEventListener("pointerleave", event => {
      if (event.pointerType === "mouse") select(null);
    });
    canvas.addEventListener("keydown", event => {
      const last = bins.length - 1;
      const target = {
        ArrowLeft: Math.max(0, (focus ?? bins.length) - 1),
        ArrowRight: Math.min(last, (focus ?? last - 1) + 1),
        Home: 0,
        End: last,
      }[event.key];
      if (event.key === "Escape") select(null);
      else if (target !== undefined) {
        event.preventDefault();
        select(target);
      }
    });
    const capKey = `water.cap.${cap.dataset.account}`;
    function restoreCap() {
      try {
        cap.checked = localStorage.getItem(capKey) !== "off";
      } catch {
        // Without browser storage the checkbox still works on this page.
      }
    }
    restoreCap();
    cap.addEventListener("change", () => {
      try {
        localStorage.setItem(capKey, cap.checked ? "on" : "off");
      } catch {
        // Storage can be disabled or full.
      }
      redraw();
    });
    window.addEventListener("pageshow", event => {
      if (event.persisted) {
        restoreCap();
        redraw();
      }
    });
    chart.hidden = false;
    new ResizeObserver(redraw).observe(canvas);
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", redraw);
  }
}
