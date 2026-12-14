"use strict";

{
  const chart = document.getElementById("weight-chart");
  const canvas = chart.querySelector("canvas");
  const context = canvas.getContext("2d");
  if (context) {
    const source = document.getElementById("weight-chart-data");
    const points = JSON.parse(source.textContent).map(point => ({
      ...point,
      day: Date.parse(point.date),
    }));
    const firstYear = new Date(points[0].day).getUTCFullYear();
    const lastYear = new Date(points[points.length - 1].day).getUTCFullYear();
    const years = Array.from({length: lastYear - firstYear + 1}, (_, index) => lastYear - index);
    const yearSelect = document.getElementById("weight-chart-year");
    const startYearSelect = document.getElementById("weight-chart-start-year");
    const endYearSelect = document.getElementById("weight-chart-end-year");
    const quarterSelect = document.getElementById("weight-chart-quarter");
    const zoomOut = document.getElementById("weight-chart-zoom-out");
    const zoomIn = document.getElementById("weight-chart-zoom-in");
    const reset = document.getElementById("weight-chart-reset");
    const status = document.getElementById("weight-chart-range");
    const reading = document.getElementById("weight-chart-reading");
    const hint = document.getElementById("weight-chart-hint");
    const day = 86_400_000;
    const minimumSpan = 2 * day;
    const shortDate = new Intl.DateTimeFormat("de-DE", {
      day: "2-digit", month: "2-digit", timeZone: "UTC",
    });
    const fullDate = new Intl.DateTimeFormat("de-DE", {
      day: "2-digit", month: "2-digit", year: "numeric", timeZone: "UTC",
    });
    const monthDate = new Intl.DateTimeFormat("de-DE", {month: "short", timeZone: "UTC"});
    const monthYearDate = new Intl.DateTimeFormat("de-DE", {
      month: "short", year: "numeric", timeZone: "UTC",
    });
    const number = new Intl.NumberFormat("de-DE", {maximumFractionDigits: 3});
    const style = getComputedStyle(chart);
    const tone = name => getComputedStyle(chart).getPropertyValue(name).trim();
    let measurementColor = tone("--measurement-color");
    let averageColor = tone("--average-color");
    const measurementWidth = Number(style.getPropertyValue("--measurement-width"));
    const averageWidth = Number(style.getPropertyValue("--average-width"));
    let period;
    let range;
    let visible;
    let plot;
    let focus;
    let drag;
    let frame;

    function monthStart(year, month) {
      const date = new Date(0);
      date.setUTCFullYear(year, month, 1);
      return date.getTime();
    }

    function clearReading() {
      focus = null;
      reading.textContent = "";
    }

    function setRange(start, end) {
      range = {start, end};
      visible = points.filter(point => start <= point.day && point.day < end);
      plot = null;
      drag = null;
      clearReading();
      const interval = `${fullDate.format(start)} – ${fullDate.format(end - day)}`;
      status.textContent = visible.length ? interval : `${interval} · Keine Messungen`;
      canvas.hidden = visible.length === 0;
      zoomIn.disabled = !visible.length || end - start <= minimumSpan;
      hint.hidden = zoomIn.disabled;
      zoomOut.disabled = reset.disabled = start === period.start && end === period.end;
      redraw();
    }

    function choosePeriod() {
      const selection = yearSelect.value;
      const custom = selection === "range";
      const single = selection !== "all" && !custom;
      startYearSelect.labels[0].hidden = endYearSelect.labels[0].hidden = !custom;
      quarterSelect.labels[0].hidden = !single;
      const from = single ? Number(selection) : custom ? Number(startYearSelect.value) : firstYear;
      const to = single ? from : custom ? Number(endYearSelect.value) : lastYear;
      const quarter = single ? Number(quarterSelect.value) : 0;
      const firstMonth = quarter ? (quarter - 1) * 3 : 0;
      const lastMonth = quarter ? firstMonth + 3 : 12;
      period = {start: monthStart(from, firstMonth), end: monthStart(to, lastMonth)};
      setRange(period.start, period.end);
    }

    function zoom(factor) {
      const maxDays = (period.end - period.start) / day;
      const targetDays = Math.min(maxDays, Math.max(minimumSpan / day, Math.round(
        (range.end - range.start) / day * factor,
      )));
      const span = targetDays * day;
      const midpoint = factor < 1
        ? visible[Math.floor(visible.length / 2)].day
        : (range.start + range.end) / 2;
      const start = Math.min(period.end - span, Math.max(period.start, Math.round((midpoint - span / 2) / day) * day));
      setRange(start, start + span);
    }

    function redraw() {
      if (!frame) {
        frame = requestAnimationFrame(() => {
          frame = null;
          draw();
        });
      }
    }

    function verticalScale() {
      let minimum = Infinity;
      let maximum = -Infinity;
      for (const point of visible) {
        minimum = Math.min(minimum, point.weight, point.average ?? point.weight);
        maximum = Math.max(maximum, point.weight, point.average ?? point.weight);
      }
      const padding = Math.max(0.1, (maximum - minimum) * 0.08);
      const roughStep = (maximum - minimum + 2 * padding) / 4;
      const power = 10 ** Math.floor(Math.log10(roughStep));
      const step = [1, 2, 2.5, 5, 10].find(factor => factor * power >= roughStep) * power;
      const bottom = Math.max(0, Math.floor((minimum - padding) / step) * step);
      const top = Math.ceil((maximum + padding) / step) * step;
      return {bottom, top, step};
    }

    function mark(x, y, color, radius, hollow = false) {
      context.beginPath();
      context.arc(x, y, radius, 0, Math.PI * 2);
      context.fillStyle = hollow ? tone("--chart-point-fill") : color;
      context.fill();
      if (hollow) {
        context.strokeStyle = color;
        context.lineWidth = 2;
        context.stroke();
      }
    }

    function drawSeries(key, color, width, radius) {
      let first = true;
      context.beginPath();
      for (const point of visible) {
        if (point[key] === null) continue;
        const x = plot.x(point.day);
        const y = plot.y(point[key]);
        if (first) context.moveTo(x, y);
        else context.lineTo(x, y);
        first = false;
      }
      context.strokeStyle = color;
      context.lineWidth = width;
      context.stroke();
      for (const point of visible) {
        if (point[key] === null) continue;
        const missing = key === "weight" && point.missing;
        if (visible.length <= 95 || missing) {
          mark(plot.x(point.day), plot.y(point[key]), color, missing ? 4 : radius, missing);
        }
      }
    }

    function draw() {
      if (canvas.hidden) return;
      const {width, height} = canvas.getBoundingClientRect();
      if (width < 90 || height < 80) return;
      const scale = window.devicePixelRatio || 1;
      canvas.width = width * scale;
      canvas.height = height * scale;
      context.scale(scale, scale);
      context.font = "12px system-ui, sans-serif";

      const axis = verticalScale();
      const left = Math.ceil(context.measureText(`${number.format(axis.top)} kg`).width) + 10;
      const right = width - 18;
      const top = 12;
      const bottom = height - 23;
      const span = range.end - range.start;
      plot = {
        left, right, top, bottom,
        x: date => left + (right - left) * (date - range.start) / span,
        y: value => bottom - (bottom - top) * (value - axis.bottom) / (axis.top - axis.bottom),
      };

      context.textAlign = "right";
      context.textBaseline = "middle";
      context.fillStyle = tone("--chart-label");
      context.strokeStyle = tone("--chart-grid");
      const verticalTicks = Math.round((axis.top - axis.bottom) / axis.step);
      for (let i = 0; i <= verticalTicks; i++) {
        const value = axis.bottom + i * axis.step;
        const y = plot.y(value);
        context.beginPath();
        context.moveTo(left, y);
        context.lineTo(right, y);
        context.stroke();
        context.fillText(`${number.format(value)} kg`, left - 6, y);
      }

      const days = span / day;
      const spansYears = new Date(range.start).getUTCFullYear() !== new Date(range.end - day).getUTCFullYear();
      const tickSpacing = spansYears ? 88 : 65;
      const tickCount = Math.min(days, Math.max(2, Math.floor((right - left) / tickSpacing)));
      const formatter = spansYears ? monthYearDate : days > 180 && tickCount <= 6 ? monthDate : shortDate;
      for (let index = 0; index < tickCount; index++) {
        const date = range.start + Math.round((days - 1) * index / (tickCount - 1)) * day;
        context.textAlign = index ? (index === tickCount - 1 ? "right" : "center") : "left";
        context.fillText(formatter.format(date), plot.x(date), height - 9);
      }

      drawSeries("weight", measurementColor, measurementWidth, 1.75);
      drawSeries("average", averageColor, averageWidth, 2.5);
      if (focus !== null) {
        const x = plot.x(focus.day);
        context.strokeStyle = tone("--chart-zero");
        context.lineWidth = 1;
        context.beginPath();
        context.moveTo(x, top);
        context.lineTo(x, bottom);
        context.stroke();
        mark(x, plot.y(focus.weight), measurementColor, 4, focus.missing);
        if (focus.average !== null) mark(x, plot.y(focus.average), averageColor, 4);
      }
      if (drag !== null) {
        context.fillStyle = tone("--chart-range");
        context.fillRect(drag.start, top, drag.end - drag.start, bottom - top);
      }
    }

    function plotPosition(event) {
      const box = canvas.getBoundingClientRect();
      return {
        x: Math.max(plot.left, Math.min(plot.right, event.clientX - box.left)),
        y: event.clientY - box.top,
      };
    }

    function selectMeasurement(position) {
      let nearest = null;
      let closestX = Infinity;
      let closestY = Infinity;
      for (const point of visible) {
        const dx = Math.abs(plot.x(point.day) - position.x);
        const dy = Math.abs(plot.y(point.weight) - position.y);
        if (dx < closestX || (dx === closestX && dy < closestY)) {
          nearest = point;
          closestX = dx;
          closestY = dy;
        }
      }
      if (focus === nearest) return;
      focus = nearest;
      const parts = [`${fullDate.format(focus.day)}, ${focus.time} Uhr`, `${number.format(focus.weight)} kg`];
      if (focus.average !== null) parts.push(`Mittelwert ${number.format(focus.average)} kg`);
      if (focus.missing) parts.push("Fehlte bei einem späteren Google-Abruf");
      reading.textContent = parts.join(" · ");
    }

    canvas.addEventListener("pointermove", event => {
      if (!plot) return;
      const position = plotPosition(event);
      if (drag?.id === event.pointerId) drag.end = position.x;
      else if (position.y >= plot.top && position.y <= plot.bottom) selectMeasurement(position);
      else clearReading();
      redraw();
    });
    canvas.addEventListener("pointerleave", () => {
      if (!drag) {
        clearReading();
        redraw();
      }
    });
    canvas.addEventListener("pointerdown", event => {
      if (!plot || !event.isPrimary || event.button !== 0 || range.end - range.start <= minimumSpan) return;
      const position = plotPosition(event);
      if (position.y < plot.top || position.y > plot.bottom) return;
      canvas.setPointerCapture(event.pointerId);
      clearReading();
      drag = {id: event.pointerId, start: position.x, end: position.x};
      redraw();
    });
    canvas.addEventListener("pointerup", event => {
      if (drag?.id !== event.pointerId) return;
      const position = plotPosition(event);
      const dragStart = drag.start;
      drag = null;
      if (Math.abs(position.x - dragStart) > 8) {
        const dayAt = x => (x - plot.left) * ((range.end - range.start) / day) / (plot.right - plot.left);
        const start = Math.min(range.end - minimumSpan, range.start + Math.floor(dayAt(
          Math.min(position.x, dragStart),
        )) * day);
        const end = Math.min(range.end, Math.max(start + minimumSpan, range.start + Math.ceil(dayAt(
          Math.max(position.x, dragStart),
        )) * day));
        setRange(start, end);
      } else {
        selectMeasurement(position);
        redraw();
      }
    });
    canvas.addEventListener("lostpointercapture", () => {
      drag = null;
      redraw();
    });

    yearSelect.replaceChildren(
      new Option("Alle Jahre", "all"),
      new Option("Mehrere Jahre", "range"),
      ...years.map(year => new Option(year, year)),
    );
    startYearSelect.replaceChildren(...years.map(year => new Option(year, year)));
    endYearSelect.replaceChildren(...years.map(year => new Option(year, year)));
    yearSelect.value = lastYear;
    startYearSelect.value = firstYear;
    yearSelect.addEventListener("change", choosePeriod);
    startYearSelect.addEventListener("change", () => {
      if (Number(startYearSelect.value) > Number(endYearSelect.value)) endYearSelect.value = startYearSelect.value;
      choosePeriod();
    });
    endYearSelect.addEventListener("change", () => {
      if (Number(endYearSelect.value) < Number(startYearSelect.value)) startYearSelect.value = endYearSelect.value;
      choosePeriod();
    });
    quarterSelect.addEventListener("change", choosePeriod);
    zoomIn.addEventListener("click", () => zoom(0.5));
    zoomOut.addEventListener("click", () => zoom(2));
    reset.addEventListener("click", () => setRange(period.start, period.end));
    chart.hidden = false;
    choosePeriod();
    new ResizeObserver(redraw).observe(canvas);
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
      measurementColor = tone("--measurement-color");
      averageColor = tone("--average-color");
      redraw();
    });
  }
}
