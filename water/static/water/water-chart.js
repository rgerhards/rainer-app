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
    }));
    const output = document.getElementById("water-reading");
    const format = digits => new Intl.NumberFormat("de-DE", {maximumFractionDigits: digits});
    const whole = format(0);
    const tenth = format(1);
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

    function mean(entries, key) {
      const values = entries.map(entry => entry[key]).filter(value => value !== null);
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
          litres: mean(part, "litres"),
          temperature: mean(part, "temperature"),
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

    function line(points, color, y, breaks) {
      context.strokeStyle = color;
      context.lineWidth = 2;
      context.lineJoin = "round";
      context.beginPath();
      let previous = null;
      for (const point of points) {
        if (point.value === null) {
          previous = null;
          continue;
        }
        if (previous === null || breaks(previous, point)) context.moveTo(plot.x(point.at), y(point.value));
        else context.lineTo(plot.x(point.at), y(point.value));
        previous = point;
      }
      context.stroke();
      if (points.length <= 60) points.filter(point => point.value !== null).forEach(point => dot(point, color, y, 2.5));
    }

    function dot(point, color, y, radius) {
      context.fillStyle = color;
      context.beginPath();
      context.arc(plot.x(point.at), y(point.value), radius, 0, Math.PI * 2);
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

      const measured = days.filter(day => day.temperature !== null);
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
      // Ohne Temperaturen teilen sich Verbrauch und Zählerstand den Platz.
      const sections = measured.length ? [0.46, 0.27, 0.27] : [0.6, 0, 0.4];
      const heights = sections.map(share => share * bottomEdge);

      const useBottom = heights[0] - 8;
      const useY = panel(title, "Litern", useColor, 34, useBottom, scale(known.length ? known : [1], true, 1), left, right);
      context.fillStyle = useColor;
      for (const bin of bins) {
        if (bin.litres === null) continue;
        const from = plot.x(bin.at);
        const slot = plot.x(bin.end) - from;
        const gap = slot > 6 ? 2 : slot > 3 ? 1 : 0.5;
        const top = useY(bin.litres);
        // Der letzte Abschnitt kann aus wenigen Tagen bestehen und schmaler als die Lücke sein.
        const barWidth = Math.max(0.5, Math.min(slot - gap, 36));
        context.globalAlpha = bin.averaged ? 0.6 : 1;
        context.beginPath();
        context.roundRect(from + (slot - barWidth) / 2, top, barWidth, useBottom - top,
          [Math.min(4, barWidth / 2, useBottom - top), Math.min(4, barWidth / 2, useBottom - top), 0, 0]);
        context.fill();
      }
      context.globalAlpha = 1;

      const temperatures = bins.map(bin => ({at: (bin.at + bin.end) / 2, value: bin.temperature}));
      let temperatureY = null;
      if (measured.length) {
        const color = tone("--water-temperature");
        temperatureY = panel("Tagesmitteltemperatur", "°C", color, heights[0] + 34, heights[0] + heights[1] - 8,
          scale(temperatures.map(point => point.value).filter(value => value !== null), false, 3), left, right);
        line(temperatures, color, temperatureY, () => false);
      }
      if (meterAxis) {
        const color = tone("--water-meter");
        const meterY = panel("Zählerstand", "m³", color, heights[0] + heights[1] + 34, bottomEdge - 4, meterAxis, left, right);
        line(readings, color, meterY, (before, after) => after.value < before.value);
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
        if (temperatureY && temperatures[focus].value !== null) dot(temperatures[focus], tone("--water-temperature"), temperatureY, 4);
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
        if (bin.temperature !== null) parts.push(`${tenth.format(bin.temperature)} °C`);
        const reading = readings.findLast(entry => entry.at < bin.end);
        if (reading) parts.push(`Zähler ${meter.format(reading.value)} m³`);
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
    chart.hidden = false;
    new ResizeObserver(redraw).observe(canvas);
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", redraw);
  }
}
