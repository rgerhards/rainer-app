"use strict";

{
  // Segment order: top, upper right, lower right, bottom, lower left, upper left, middle.
  const digits = new Map([
    ["1111110", "0"], ["0110000", "1"], ["1101101", "2"], ["1111001", "3"],
    ["0110011", "4"], ["1011011", "5"], ["1011111", "6"], ["1110000", "7"],
    ["1111111", "8"], ["1111011", "9"],
  ]);
  const segmentRegions = [
    [0.26, 0.74, 0, 0.18],
    [0.68, 1, 0.20, 0.40],
    [0.68, 1, 0.60, 0.80],
    [0.26, 0.74, 0.82, 1],
    [0, 0.32, 0.60, 0.80],
    [0, 0.32, 0.20, 0.40],
    [0.26, 0.74, 0.41, 0.59],
  ];

  function getGrayscale(imageData, limit) {
    const scale = Math.min(1, limit / Math.max(imageData.width, imageData.height));
    const width = Math.floor(imageData.width * scale);
    const height = Math.floor(imageData.height * scale);
    const pixels = new Uint8Array(width * height);
    const histogram = new Uint32Array(256);
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        const index = (Math.floor(y / scale) * imageData.width + Math.floor(x / scale)) * 4;
        const gray = Math.round(
          0.299 * imageData.data[index] +
          0.587 * imageData.data[index + 1] +
          0.114 * imageData.data[index + 2],
        );
        pixels[y * width + x] = gray;
        histogram[gray]++;
      }
    }
    return {width, height, pixels, histogram, scale};
  }

  function getThresholds(histogram, size) {
    // Otsu's threshold gives the two brightness populations even when their sizes differ.
    const total = histogram.reduce((sum, count, value) => sum + count * value, 0);
    let darkerCount = 0;
    let darkerTotal = 0;
    let bestVariance = 0;
    let darkerMean = 0;
    let lighterMean = 0;
    for (let value = 0; value < 255; value++) {
      darkerCount += histogram[value];
      darkerTotal += histogram[value] * value;
      const lighterCount = size - darkerCount;
      if (!darkerCount || !lighterCount) continue;
      const dark = darkerTotal / darkerCount;
      const light = (total - darkerTotal) / lighterCount;
      const variance = darkerCount * lighterCount * (light - dark) ** 2;
      if (variance > bestVariance) {
        bestVariance = variance;
        darkerMean = dark;
        lighterMean = light;
      }
    }
    const contrast = lighterMean - darkerMean;
    return contrast < 20 ? [] : [0.24, 0.38, 0.5, 0.62].map(fraction => darkerMean + fraction * contrast);
  }

  function getForeground({width, height, pixels}, threshold, dark) {
    const mask = Uint8Array.from(pixels, pixel => Number((pixel < threshold) === dark));
    const minArea = Math.max(3, Math.round(height ** 2 * 0.0004));
    const foreground = new Uint8Array(mask.length);
    const components = [];
    visitComponents(mask, width, height, (box, queue, size) => {
      if ((box.left === 0 || box.right === width - 1) &&
          box.bottom - box.top >= height * 0.30 &&
          box.right - box.left < height * 0.60) components.push({...box, clipped: true});
      if (box.left === 0 || box.top === 0 || box.right === width - 1 || box.bottom === height - 1 ||
          size < minArea || size > mask.length / 2) return;
      for (let index = 0; index < size; index++) foreground[queue[index]] = 1;
      components.push(box);
    });
    return prepareForeground(foreground, components, width, height);
  }

  function visitComponents(mask, width, height, visit) {
    const queue = new Int32Array(mask.length);
    for (let start = 0; start < mask.length; start++) {
      if (!mask[start]) continue;
      mask[start] = 0;
      queue[0] = start;
      let size = 1;
      const box = {left: width, top: height, right: -1, bottom: -1};
      for (let index = 0; index < size; index++) {
        const position = queue[index];
        const x = position % width;
        const y = Math.floor(position / width);
        box.left = Math.min(box.left, x);
        box.top = Math.min(box.top, y);
        box.right = Math.max(box.right, x);
        box.bottom = Math.max(box.bottom, y);
        for (let row = Math.max(0, y - 1); row <= Math.min(height - 1, y + 1); row++) {
          for (let col = Math.max(0, x - 1); col <= Math.min(width - 1, x + 1); col++) {
            const neighbor = row * width + col;
            if (!mask[neighbor]) continue;
            mask[neighbor] = 0;
            queue[size++] = neighbor;
          }
        }
      }
      visit(box, queue, size);
    }
  }

  function getGlyphs(mask, width, height, slope, shear) {
    const shifted = new Uint8Array(mask.length);
    const columns = Array.from({length: width}, () => ({top: height, bottom: -1}));
    for (let x = 0; x < width; x++) {
      const offset = Math.round(slope * (x - width / 2));
      for (let y = Math.max(0, -offset); y < Math.min(height, height - offset); y++) {
        if (!mask[y * width + x]) continue;
        const row = y + offset;
        const col = x + Math.round(shear * (row - height / 2));
        if (col < 0 || col >= width) continue;
        shifted[row * width + col] = 1;
        columns[col].top = Math.min(columns[col].top, row);
        columns[col].bottom = Math.max(columns[col].bottom, row);
      }
    }
    const runs = [];
    for (let x = 0; x < width; x++) {
      const {top, bottom} = columns[x];
      if (bottom < 0) continue;
      const last = runs[runs.length - 1];
      if (last && last.right === x - 1) {
        last.right = x;
        last.top = Math.min(last.top, top);
        last.bottom = Math.max(last.bottom, bottom);
      } else {
        runs.push({left: x, right: x, top, bottom});
      }
    }
    if (!runs.length) return {shifted, glyphs: []};
    const rowTop = Math.min(...runs.map(run => run.top));
    const rowBottom = Math.max(...runs.map(run => run.bottom));
    const rowHeight = rowBottom - rowTop + 1;
    const segmentGap = Math.min(4, Math.floor(rowHeight * 0.045));
    const isDot = run => run.top >= rowTop + rowHeight * 0.72 &&
      run.right - run.left + 1 <= rowHeight * 0.24;
    const glyphs = [];
    for (const run of runs) {
      const last = glyphs[glyphs.length - 1];
      // Disconnected horizontal and vertical strokes may leave short empty columns.
      if (last && run.left - last.right - 1 <= segmentGap && !isDot(last) && !isDot(run)) {
        last.right = run.right;
        last.top = Math.min(last.top, run.top);
        last.bottom = Math.max(last.bottom, run.bottom);
      } else {
        glyphs.push(run);
      }
    }
    return {shifted, glyphs};
  }

  function segmentCoverage(mask, width, left, right, top, bottom, horizontal) {
    // Measure ink along each scanline in the stroke's center, leaving space for tapered ends.
    let best = 0;
    const lines = horizontal ? bottom - top : right - left;
    const length = horizontal ? right - left : bottom - top;
    for (let line = 0; line < lines; line++) {
      let filled = 0;
      for (let step = 0; step < length; step++) {
        const x = left + (horizontal ? step : line);
        const y = top + (horizontal ? line : step);
        filled += mask[y * width + x];
      }
      best = Math.max(best, filled / length);
    }
    return best;
  }

  function getDigit(mask, width, glyph, rowTop, rowHeight) {
    const glyphWidth = glyph.right - glyph.left + 1;
    const glyphHeight = glyph.bottom - glyph.top + 1;
    if (glyphHeight < rowHeight * 0.76 || glyphWidth > rowHeight * 0.93) return null;
    if (glyphWidth < rowHeight * 0.27) {
      // The leading 1 can be only two aligned strokes, with no full-width cell.
      const upper = segmentCoverage(mask, width, glyph.left, glyph.right + 1,
        Math.floor(rowTop + 0.16 * rowHeight), Math.ceil(rowTop + 0.43 * rowHeight), false);
      const lower = segmentCoverage(mask, width, glyph.left, glyph.right + 1,
        Math.floor(rowTop + 0.56 * rowHeight), Math.ceil(rowTop + 0.83 * rowHeight), false);
      const center = segmentCoverage(mask, width, glyph.left, glyph.right + 1,
        Math.floor(rowTop + 0.47 * rowHeight), Math.ceil(rowTop + 0.53 * rowHeight), true);
      return upper >= 0.77 && lower >= 0.77 && center <= 0.33 ? "1" : null;
    }
    const pattern = segmentRegions.map(([left, right, top, bottom], index) => {
      const coverage = segmentCoverage(mask, width,
        Math.floor(glyph.left + left * glyphWidth), Math.ceil(glyph.left + right * glyphWidth),
        Math.floor(rowTop + top * rowHeight), Math.ceil(rowTop + bottom * rowHeight),
        index === 0 || index === 3 || index === 6,
      );
      if (coverage >= 0.70) return "1";
      if (coverage <= 0.38) return "0";
      return "?";
    });
    return digits.get(pattern.join("")) ?? null;
  }

  function prepareForeground(foreground, components, width, height) {
    const wholeStrokes = components.filter(box => !box.clipped && box.bottom - box.top >= height * 0.27);
    const lineBottom = Math.max(...wholeStrokes.map(box => box.bottom));
    const lineHeight = lineBottom - Math.min(...wholeStrokes.map(box => box.top)) + 1;
    const dots = components.filter(box => {
      const span = box.bottom - box.top + 1;
      const across = box.right - box.left + 1;
      return !box.clipped && span >= 2 && across >= 2 && span <= lineHeight * 0.19 &&
        across <= lineHeight * 0.19 && across >= span * 0.5 && span >= across * 0.5 &&
        box.top >= lineBottom - lineHeight * 0.17 && box.bottom <= lineBottom + lineHeight * 0.10;
    });
    for (const dot of dots) {
      for (let y = dot.top; y <= dot.bottom; y++) {
        foreground.fill(0, y * width + dot.left, y * width + dot.right + 1);
      }
    }
    return {foreground, dots, clipped: components.filter(box => box.clipped)};
  }

  function readDisplay({foreground, dots, clipped}, width, height, slope, shear) {
    const {shifted, glyphs} = getGlyphs(foreground, width, height, slope, shear);
    if (glyphs.length < 2 || glyphs.length > 6) return null;
    const tallest = Math.max(...glyphs.map(glyph => glyph.bottom - glyph.top + 1));
    if (tallest < 16 || tallest < height * 0.24) return null;
    const fullSize = glyphs.filter(glyph => glyph.bottom - glyph.top + 1 >= tallest * 0.76);
    const top = Math.min(...fullSize.map(glyph => glyph.top));
    const bottom = Math.max(...fullSize.map(glyph => glyph.bottom));
    const rowHeight = bottom - top + 1;
    if (clipped.some(box => box.top <= top + rowHeight * 0.5 &&
        box.bottom >= bottom - rowHeight * 0.5)) return null;
    for (const dot of dots) {
      const center = (dot.left + dot.right) / 2 + shear * ((dot.top + dot.bottom - height) / 2);
      const following = glyphs.findIndex(glyph => (glyph.left + glyph.right) / 2 > center);
      if (following < 1 || center < glyphs[following - 1].right - rowHeight * 0.15 ||
          center > glyphs[following - 1].right + rowHeight * 0.36) return null;
      glyphs.splice(following, 0, {...dot, decimal: true});
    }
    let reading = "";
    for (const glyph of glyphs) {
      const glyphWidth = glyph.right - glyph.left + 1;
      const glyphHeight = glyph.bottom - glyph.top + 1;
      if (glyph.decimal || (glyphWidth <= rowHeight * 0.24 && glyphHeight <= rowHeight * 0.24 &&
          glyphWidth <= glyphHeight * 1.65 &&
          glyph.top >= top + rowHeight * 0.72 && glyph.bottom <= bottom + rowHeight * 0.12)) {
        reading += ".";
        continue;
      }
      const digit = getDigit(shifted, width, glyph, top, rowHeight);
      if (digit === null) return null;
      reading += digit;
    }
    if (!/^[1-9]\d{1,2}(?:\.\d{1,2})?$/.test(reading)) return null;
    const weight = Number(reading);
    if (weight < 10 || weight > 350) return null;
    const shearMargin = Math.ceil(Math.abs(shear) * height / 2);
    const slopeMargin = Math.ceil(Math.abs(slope) * width / 2);
    return {
      value: weight, decimal: reading.includes("."),
      box: {left: glyphs[0].left - shearMargin, top: top - slopeMargin,
        right: glyphs[glyphs.length - 1].right + shearMargin, bottom: bottom + slopeMargin},
    };
  }

  function readCrop(grayscale, requireDecimal = false) {
    const {width, height, histogram} = grayscale;
    const candidates = new Map();
    if (width < 20 || height < 20) return candidates;
    for (const threshold of getThresholds(histogram, width * height)) {
      for (const dark of [true, false]) {
        const foreground = getForeground(grayscale, threshold, dark);
        // Correct a tilted baseline and the italic strokes common on LCDs independently.
        for (const shear of [0, 0.07, 0.13, -0.07, -0.13]) {
          for (const slope of [0, -0.045, 0.045, -0.09, 0.09]) {
            const reading = readDisplay(foreground, width, height, slope, shear);
            if (reading && (!requireDecimal || reading.decimal) && !candidates.has(reading.value)) {
              candidates.set(reading.value, reading.box);
            }
            if (candidates.size > 1) return candidates;
          }
        }
      }
    }
    return candidates;
  }

  function integralBrightness({width, height, pixels}) {
    const sums = new Uint32Array((width + 1) * (height + 1));
    const stride = width + 1;
    for (let y = 0; y < height; y++) {
      let rowSum = 0;
      for (let x = 0; x < width; x++) {
        rowSum += pixels[y * width + x];
        sums[(y + 1) * stride + x + 1] = sums[y * stride + x + 1] + rowSum;
      }
    }
    return sums;
  }

  function findWindows({width, height, pixels}, sums, radius, dark) {
    const stride = width + 1;
    const mask = new Uint8Array(pixels.length);
    for (let y = 0; y < height; y++) {
      const top = Math.max(0, y - radius) * stride;
      const bottom = Math.min(height, y + radius + 1) * stride;
      for (let x = 0; x < width; x++) {
        const left = Math.max(0, x - radius);
        const right = Math.min(width, x + radius + 1);
        const total = sums[bottom + right] - sums[top + right] - sums[bottom + left] + sums[top + left];
        const mean = total / ((bottom - top) / stride * (right - left));
        const difference = mean - pixels[y * width + x];
        mask[y * width + x] = Number((dark ? difference : -difference) >= 17);
      }
    }
    const strokes = [];
    visitComponents(mask, width, height, (box, queue, size) => {
      const span = box.bottom - box.top + 1;
      const across = box.right - box.left + 1;
      if (span >= 13 && span <= radius * 9 && across >= span * 0.14 &&
          across <= span * 0.84 && size >= span * across * 0.16) strokes.push({...box, span});
    });

    // Similar, horizontally aligned strokes produce a candidate row at any image location.
    strokes.sort((first, second) => first.left - second.left);
    const windows = [];
    for (const anchor of strokes) {
      const left = anchor.left;
      let right = anchor.right;
      let top = anchor.top;
      let bottom = anchor.bottom;
      let count = 1;
      for (const stroke of strokes) {
        if (stroke === anchor || stroke.left < left) continue;
        if (stroke.left - right > anchor.span * 0.58) break;
        if (Math.abs(stroke.top - anchor.top) > anchor.span * 0.22 ||
            Math.abs(stroke.bottom - anchor.bottom) > anchor.span * 0.22) continue;
        top = Math.min(top, stroke.top);
        bottom = Math.max(bottom, stroke.bottom);
        right = Math.max(right, stroke.right);
        count++;
      }
      if (count < 2 || right - left < anchor.span * 0.65 || right - left > anchor.span * 4) continue;
      const margin = Math.max(3, Math.round(anchor.span * 0.05));
      windows.push({left: Math.max(0, left - margin), top: Math.max(0, top - margin),
        right: Math.min(width - 1, right + margin), bottom: Math.min(height - 1, bottom + margin),
        score: count * (bottom - top)});
      // An aligned pair can also anchor a row with an unusually narrow leading digit.
      if (count === 2) windows.push({...windows[windows.length - 1],
        left: Math.max(0, left - Math.round(anchor.span * 0.72)),
        score: count * (bottom - top) - margin});
    }
    return windows;
  }

  function extractWindow({pixels, width: sourceWidth}, box) {
    const width = box.right - box.left + 1;
    const height = box.bottom - box.top + 1;
    const sample = new Uint8Array(width * height);
    const histogram = new Uint32Array(256);
    for (let y = 0; y < height; y++) {
      const start = (box.top + y) * sourceWidth + box.left;
      const row = pixels.subarray(start, start + width);
      sample.set(row, y * width);
      for (const pixel of row) histogram[pixel]++;
    }
    return {width, height, pixels: sample, histogram};
  }

  function toImageCrop(box, left, top, scale, imageData) {
    const x = Math.max(0, Math.floor((left + box.left - 3) / scale));
    const y = Math.max(0, Math.floor((top + box.top - 3) / scale));
    const right = Math.min(imageData.width, Math.ceil((left + box.right + 4) / scale));
    const bottom = Math.min(imageData.height, Math.ceil((top + box.bottom + 4) / scale));
    return [x, y, right - x, bottom - y];
  }

  // The digits must be upright and the scale configured to show kilograms.
  globalThis.analyzeWeight = function analyzeWeight(imageData) {
    const failure = (reason, crop = null) => ({value: null, crop, reason, version: "2"});
    const success = (value, crop) => ({value, crop, reason: "", version: "2"});
    if (!imageData || !Number.isInteger(imageData.width) || !Number.isInteger(imageData.height) ||
        imageData.width < 20 || imageData.height < 20 ||
        imageData.data?.length !== imageData.width * imageData.height * 4) {
      return failure("Das Bild ist zu klein oder konnte nicht gelesen werden.");
    }
    const near = getGrayscale(imageData, 400);
    const direct = readCrop(near);
    if (direct.size > 1) return failure("Die Ziffern sind mehrdeutig.");
    if (direct.size === 1) {
      const [value, box] = direct.entries().next().value;
      return success(value, toImageCrop(box, 0, 0, near.scale, imageData));
    }
    const scene = getGrayscale(imageData, 1280);
    const sums = integralBrightness(scene);
    const windows = [4, 8, 16, 28].flatMap(radius => [true, false].flatMap(
      dark => findWindows(scene, sums, radius, dark),
    )).sort((first, second) => second.score - first.score);
    const inspected = [];
    const candidates = new Map();
    for (const box of windows) {
      if (inspected.some(other => ["left", "top", "right", "bottom"]
        .every(edge => Math.abs(other[edge] - box[edge]) <= 2))) continue;
      if (inspected.length >= 24) break;
      inspected.push(box);
      for (const [value, bounds] of readCrop(extractWindow(scene, box), true)) {
        const crop = toImageCrop(bounds, box.left, box.top, scene.scale, imageData);
        if (!candidates.has(value)) candidates.set(value, crop);
      }
      if (candidates.size > 1) return failure("Die Ziffern sind mehrdeutig.");
    }
    if (candidates.size === 1) return success(...candidates.entries().next().value);
    return failure("Keine eindeutig lesbare Anzeige gefunden.");
  };

  globalThis.recognizeWeight = imageData => globalThis.analyzeWeight(imageData).value;
}
