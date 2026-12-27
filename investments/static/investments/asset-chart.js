document.querySelectorAll("[data-asset-chart]").forEach((section) => {
  const market = section.hasAttribute("data-market-chart");
  const primaryMetric = market ? "close" : "value";
  const dayMs = 86_400_000;
  const rows = JSON.parse(section.querySelector('script[type="application/json"]').textContent).map((row) => ({
    ...row,
    timestamp: Date.parse(row.date),
    [primaryMetric]: Number(row[primaryMetric]),
    unit_price: market || row.unit_price === null ? null : Number(row.unit_price),
  }));
  const lastDate = new Date(rows.at(-1).timestamp);
  const legend = section.querySelector("[data-entry-legend]");
  const entries = legend ? JSON.parse(legend.previousElementSibling.textContent) : null;
  const metrics = [...section.querySelectorAll("[data-chart-metric]")];
  const ranges = [...section.querySelectorAll("[data-chart-range]")];

  const plot = section.querySelector("[data-chart-plot]");
  const svg = section.querySelector("[data-chart-svg]");
  const dateDisplay = section.querySelector("[data-chart-date]");
  const amount = section.querySelector("[data-chart-point]");
  const change = section.querySelector("[data-chart-change]");
  const noData = section.querySelector("[data-chart-empty]");
  const basis = section.querySelector("[data-chart-basis]");
  const measure = document.createElement("canvas").getContext("2d");

  const money = new Intl.NumberFormat("de-DE", {style: "currency", currency: "EUR"});
  const unit = new Intl.NumberFormat("de-DE", {
    style: "currency", currency: "EUR", minimumFractionDigits: 2, maximumFractionDigits: market ? 8 : 6,
  });
  const percent = new Intl.NumberFormat("de-DE", {
    style: "percent", signDisplay: "exceptZero", maximumFractionDigits: 2,
  });
  const compact = new Intl.NumberFormat("de-DE", {notation: "compact", maximumSignificantDigits: 4});
  const date = new Intl.DateTimeFormat("de-DE", {dateStyle: "medium", timeZone: "UTC"});
  const shortDate = new Intl.DateTimeFormat("de-DE", {day: "numeric", month: "short", timeZone: "UTC"});
  const monthDate = new Intl.DateTimeFormat("de-DE", {month: "short", year: "2-digit", timeZone: "UTC"});
  const dateYear = new Intl.DateTimeFormat("de-DE", {year: "numeric", timeZone: "UTC"});

  let metric = primaryMetric;
  let range = "max";
  let period = rows;
  let points = [];
  let activeIndex = 0;
  let axisX;
  let axisY;
  let mark;
  let height;
  const formatMoney = (value) => (metric === "value" ? money : unit).format(value);

  const firstInRange = (choice) => {
    if (choice === "max") return Number.NEGATIVE_INFINITY;
    const start = new Date(lastDate);
    if (choice === "ytd") {
      start.setUTCMonth(0, 1);
    } else {
      start.setUTCMonth(start.getUTCMonth() - Number(choice) + 1, 0);
      start.setUTCDate(Math.min(start.getUTCDate(), lastDate.getUTCDate()));
    }
    return start.getTime();
  };

  const shape = (tag, style, values = {}, text = "") => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    node.setAttribute("class", style);
    Object.entries(values).forEach(([name, value]) => node.setAttribute(name, value));
    node.textContent = text;
    return node;
  };

  const setActive = (index) => {
    if (!points.length) return;
    activeIndex = Math.max(0, Math.min(points.length - 1, index));
    const point = points[activeIndex];
    const value = formatMoney(point[metric]);
    amount.textContent = value;
    dateDisplay.textContent = date.format(point.timestamp);
    dateDisplay.dateTime = point.date;
    plot.setAttribute("aria-valuenow", activeIndex + 1);
    plot.setAttribute("aria-valuetext", `${dateDisplay.textContent}, ${value}`);
    if (mark) {
      const x = axisX(point.timestamp);
      const y = axisY(point[metric]);
      mark.replaceChildren(
        shape("line", "asset-chart-cursor", {x1: x, x2: x, y1: 8, y2: height}),
        shape("circle", "asset-chart-selection", {cx: x, cy: y, r: 5}),
      );
    }
  };

  const render = () => {
    if (!points.length) return;
    const {width, height: fullHeight} = svg.getBoundingClientRect();
    if (!width || !fullHeight) return;
    svg.setAttribute("viewBox", `0 0 ${width} ${fullHeight}`);
    const rootFont = parseFloat(getComputedStyle(document.documentElement).fontSize);
    const axisFont = rootFont * 0.75;
    measure.font = `${axisFont}px ${getComputedStyle(section).fontFamily}`;

    let low = points[0][metric];
    let high = low;
    for (const point of points) {
      low = Math.min(low, point[metric]);
      high = Math.max(high, point[metric]);
    }
    const first = period[0].timestamp;
    const last = period.at(-1).timestamp;
    const start = entries?.entry ? Math.max(first, Date.parse(entries.entry)) : first;
    const showCost = entries && entries.price !== null && metric !== "value" && start < last;
    const cost = Number(entries?.price);
    if (showCost) {
      low = Math.min(low, cost);
      high = Math.max(high, cost);
    }
    const pad = (high - low || high || 1) * 0.12;
    const bottom = Math.max(0, low - pad);
    const top = high + pad;
    const levels = [bottom, (bottom + top) / 2, top];
    const scientific = new Intl.NumberFormat("de-DE", {notation: "scientific", maximumSignificantDigits: 3});
    const yLabels = levels.map((value) => {
      const label = compact.format(value);
      return measure.measureText(label).width <= width / 3 ? label : scientific.format(value);
    });
    const left = Math.min(width * 0.45, Math.max(...yLabels.map((label) => measure.measureText(label).width)) + 11);
    const right = width - 8;
    const topMargin = axisFont;
    height = fullHeight - axisFont - 12;
    axisX = (instant) => first === last ? (left + right) / 2 : left + (instant - first) / (last - first) * (right - left);
    axisY = (value) => height - (value - bottom) / (top - bottom) * (height - topMargin);

    const graph = document.createDocumentFragment();
    levels.forEach((value, index) => {
      const y = axisY(value);
      graph.append(
        shape("line", "asset-chart-grid", {x1: left, x2: right, y1: y, y2: y}),
        shape("text", "asset-chart-axis", {x: left - 7, y, "text-anchor": "end", "dominant-baseline": "middle"}, yLabels[index]),
      );
    });

    const sameYear = period[0].date.slice(0, 4) === period.at(-1).date.slice(0, 4);
    const dateFormat = sameYear && last - first < 120 * dayMs ? shortDate : monthDate;
    const axisDates = first === last ? [first] : width >= 580
      ? [first, Math.round((first + last) / (2 * dayMs)) * dayMs, last] : [first, last];
    let priorRight = 0;
    for (const stamp of axisDates) {
      const x = axisX(stamp);
      let label = dateFormat.format(stamp);
      const anchor = first === last ? "middle" : stamp === first ? "start" : stamp === last ? "end" : "middle";
      const labelLeft = () => x - measure.measureText(label).width / ({start: Infinity, middle: 2, end: 1}[anchor]);
      if (labelLeft() < priorRight) label = dateYear.format(stamp);
      if (labelLeft() < priorRight) continue;
      graph.append(shape("text", "asset-chart-axis", {x, y: fullHeight - 4, "text-anchor": anchor}, label));
      priorRight = labelLeft() + measure.measureText(label).width + 6;
    }

    if (entries) {
      const labels = [];
      const label = (style, text) => {
        const item = document.createElement("span");
        item.className = style;
        item.textContent = text;
        labels.push(item);
      };
      if (showCost) {
        const y = axisY(cost);
        graph.append(shape("line", "asset-chart-cost", {x1: axisX(start), x2: right, y1: y, y2: y}));
        label("cost-key", `Ø Einstand heute ${unit.format(cost)}${entries.estimated ? " (geschätzt)" : ""}`);
      }
      for (const marker of entries.markers) {
        const instant = Date.parse(marker.date);
        if (instant < first || instant > last) continue;
        const x = axisX(instant);
        const estimated = marker.status === "estimated";
        const suffix = estimated ? " estimated" : "";
        graph.append(shape("line", "asset-chart-purchase" + suffix, {x1: x, x2: x, y1: topMargin, y2: height}));
        const status = estimated ? "geschätzt" : marker.status === "confirmed" ? "belegt" : "gebucht";
        label("purchase-key" + suffix, `${marker.label} ${date.format(instant)} (${status})`);
      }
      legend.replaceChildren(...labels);
      legend.hidden = !labels.length;
    }

    // Missing per-unit data breaks the line. Isolated observations remain visible as dots.
    const segments = [];
    let segment = [];
    for (const point of period) {
      if (point[metric] === null) {
        if (segment.length) segments.push(segment);
        segment = [];
      } else {
        segment.push([axisX(point.timestamp), axisY(point[metric])]);
      }
    }
    if (segment.length) segments.push(segment);
    for (const coordinates of segments) {
      if (coordinates.length > 1) {
        graph.append(shape("polyline", "asset-chart-line", {points: coordinates.join(" ")}));
      }
      if (points.length <= 24 || coordinates.length === 1) {
        for (const [cx, cy] of coordinates) graph.append(shape("circle", "asset-chart-dot", {cx, cy, r: 2.5}));
      }
    }
    mark = shape("g", "");
    graph.append(mark);
    svg.replaceChildren(graph);
    setActive(activeIndex);
  };

  const update = () => {
    const cutoff = firstInRange(range);
    period = rows.filter((row) => row.timestamp >= cutoff);
    points = period.filter((row) => row[metric] !== null);
    metrics.forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.chartMetric === metric)));
    ranges.forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.chartRange === range)));
    plot.hidden = !points.length;
    if (legend) legend.hidden = true;
    noData.hidden = points.length > 0;
    if (basis) {
      basis.textContent = metric === "value"
        ? "Der Anlagewert ändert sich auch durch Käufe und Verkäufe."
        : "Stückkurs aus Anlagewert geteilt durch Stückzahl. Ohne positive Stückzahl bleibt eine Lücke.";
    }
    change.textContent = "—";
    mark = null;
    if (!points.length) {
      dateDisplay.textContent = "";
      dateDisplay.removeAttribute("datetime");
      amount.textContent = "—";
      return;
    }
    plot.setAttribute("aria-valuemax", points.length);
    setActive(points.length - 1);
    if (points.length === 1) change.textContent = market ? "Nur ein Handelstag im Zeitraum" : "Nur ein Stichtag im Zeitraum";
    if (points.length > 1) {
      const firstPoint = points[0];
      const lastPoint = points.at(-1);
      const difference = lastPoint[metric] - firstPoint[metric];
      const relative = firstPoint[metric] > 0 ? ` · ${percent.format(difference / firstPoint[metric])}` : "";
      change.textContent = `${difference > 0 ? "+" : ""}${formatMoney(difference)}${relative}`;
      const comparison = document.createElement("span");
      comparison.className = "asset-chart-comparison";
      comparison.textContent = `${date.format(firstPoint.timestamp)} – ${date.format(lastPoint.timestamp)}`;
      change.append(comparison);
    }
    render();
  };

  if (rows.some((row) => row.unit_price !== null)) metrics[1].hidden = false;
  for (const button of metrics) {
    button.addEventListener("click", () => { metric = button.dataset.chartMetric; update(); });
  }
  for (const button of ranges) {
    button.addEventListener("click", () => { range = button.dataset.chartRange; update(); });
  }
  plot.addEventListener("keydown", (event) => {
    const targets = {
      ArrowLeft: activeIndex - 1, ArrowDown: activeIndex - 1,
      ArrowRight: activeIndex + 1, ArrowUp: activeIndex + 1,
      Home: 0, End: points.length - 1,
    };
    if (!Object.hasOwn(targets, event.key)) return;
    event.preventDefault();
    setActive(targets[event.key]);
  });
  const selectAtPointer = (event) => {
    if (!axisX || !points.length) return;
    const x = event.clientX - svg.getBoundingClientRect().left;
    let low = 0;
    let high = points.length - 1;
    while (low < high) {
      const middle = Math.floor((low + high) / 2);
      const between = (axisX(points[middle].timestamp) + axisX(points[middle + 1].timestamp)) / 2;
      if (x > between) low = middle + 1;
      else high = middle;
    }
    setActive(low);
  };
  plot.addEventListener("pointerdown", selectAtPointer);
  plot.addEventListener("pointermove", (event) => {
    if (event.pointerType === "mouse" || event.buttons) selectAtPointer(event);
  });

  section.hidden = false;
  update();
  new ResizeObserver(render).observe(svg);
});
