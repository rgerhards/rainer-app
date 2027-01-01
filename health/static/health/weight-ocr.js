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

  function getGrayscale(imageData) {
    const scale = Math.min(1, 400 / Math.max(imageData.width, imageData.height));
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
    return {width, height, pixels, histogram};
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
    return contrast < 20 ? [] : [0.38, 0.5, 0.62].map(fraction => darkerMean + fraction * contrast);
  }

  function getForeground({width, height, pixels}, threshold, dark) {
    const mask = Uint8Array.from(pixels, pixel => Number((pixel < threshold) === dark));
    const foreground = new Uint8Array(mask.length);
    const queue = new Int32Array(mask.length);
    const minArea = Math.max(3, Math.round(height ** 2 * 0.0004));
    for (let start = 0; start < mask.length; start++) {
      if (!mask[start]) continue;
      mask[start] = 0;
      queue[0] = start;
      let size = 1;
      let touchesEdge = false;
      for (let index = 0; index < size; index++) {
        const position = queue[index];
        const x = position % width;
        const y = Math.floor(position / width);
        if (x === 0 || y === 0 || x === width - 1 || y === height - 1) touchesEdge = true;
        for (let row = Math.max(0, y - 1); row <= Math.min(height - 1, y + 1); row++) {
          for (let col = Math.max(0, x - 1); col <= Math.min(width - 1, x + 1); col++) {
            const neighbor = row * width + col;
            if (!mask[neighbor]) continue;
            mask[neighbor] = 0;
            queue[size++] = neighbor;
          }
        }
      }
      if (touchesEdge || size < minArea || size > mask.length / 2) continue;
      for (let index = 0; index < size; index++) foreground[queue[index]] = 1;
    }
    return foreground;
  }

  function getGlyphs(mask, width, height, slope) {
    const shifted = new Uint8Array(mask.length);
    const columns = Array.from({length: width}, () => ({top: height, bottom: -1}));
    for (let x = 0; x < width; x++) {
      const offset = Math.round(slope * (x - width / 2));
      for (let y = Math.max(0, -offset); y < Math.min(height, height - offset); y++) {
        if (!mask[y * width + x]) continue;
        const row = y + offset;
        shifted[row * width + x] = 1;
        columns[x].top = Math.min(columns[x].top, row);
        columns[x].bottom = Math.max(columns[x].bottom, row);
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

  function readDisplay(mask, width, height, slope) {
    const {shifted, glyphs} = getGlyphs(mask, width, height, slope);
    if (glyphs.length < 2 || glyphs.length > 6) return null;
    const tallest = Math.max(...glyphs.map(glyph => glyph.bottom - glyph.top + 1));
    if (tallest < 16 || tallest < height * 0.24) return null;
    const fullSize = glyphs.filter(glyph => glyph.bottom - glyph.top + 1 >= tallest * 0.76);
    const top = Math.min(...fullSize.map(glyph => glyph.top));
    const bottom = Math.max(...fullSize.map(glyph => glyph.bottom));
    const rowHeight = bottom - top + 1;
    let reading = "";
    for (const glyph of glyphs) {
      const glyphWidth = glyph.right - glyph.left + 1;
      const glyphHeight = glyph.bottom - glyph.top + 1;
      if (glyphWidth <= rowHeight * 0.24 && glyphHeight <= rowHeight * 0.24 &&
          glyph.top >= top + rowHeight * 0.72 && glyph.bottom <= bottom + rowHeight * 0.12) {
        reading += ".";
        continue;
      }
      const digit = getDigit(shifted, width, glyph, top, rowHeight);
      if (digit === null) return null;
      reading += digit;
    }
    if (!/^[1-9]\d{1,2}(?:\.\d{1,2})?$/.test(reading)) return null;
    const weight = Number(reading);
    return weight >= 10 && weight <= 350 ? weight : null;
  }

  // The caller centers the upright digits of a scale configured to show kilograms.
  // Return a suggestion for confirmation or null when the read is uncertain.
  globalThis.recognizeWeight = function recognizeWeight(imageData) {
    if (!imageData || !Number.isInteger(imageData.width) || !Number.isInteger(imageData.height) ||
        imageData.width < 20 || imageData.height < 20 ||
        imageData.data?.length !== imageData.width * imageData.height * 4) return null;
    // A portrait camera frame often contains much more housing than LCD.
    // Try the horizontal band first. Never trim the sides of the digit row.
    const band = Math.round(imageData.width * 0.56);
    if (imageData.height > imageData.width && band >= 20) {
      const start = Math.floor((imageData.height - band) / 2) * imageData.width * 4;
      const reading = recognizeCrop({
        width: imageData.width, height: band,
        data: imageData.data.subarray(start, start + band * imageData.width * 4),
      });
      if (reading !== null) return reading;
    }
    return recognizeCrop(imageData);
  };

  function recognizeCrop(imageData) {
    const grayscale = getGrayscale(imageData);
    const {width, height, histogram} = grayscale;
    if (width < 20 || height < 20) return null;
    const candidates = new Set();
    for (const threshold of getThresholds(histogram, width * height)) {
      for (const dark of [true, false]) {
        const foreground = getForeground(grayscale, threshold, dark);
        for (const slope of [0, -0.045, 0.045, -0.09, 0.09]) {
          const weight = readDisplay(foreground, width, height, slope);
          if (weight !== null) candidates.add(weight);
          if (candidates.size > 1) return null;
        }
      }
    }
    return candidates.size === 1 ? candidates.values().next().value : null;
  }
}
