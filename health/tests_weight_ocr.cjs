"use strict";

const assert = require("node:assert/strict");
const {test} = require("node:test");
require("./static/health/weight-ocr.js");

const segments = [
  [6, 0, 29, 6], [29, 6, 35, 29], [29, 34, 35, 57], [6, 57, 29, 63],
  [0, 34, 6, 57], [0, 6, 6, 29], [6, 28, 29, 35],
];
const shapes = [
  [0, 1, 2, 3, 4, 5], [1, 2], [0, 1, 3, 4, 6], [0, 1, 2, 3, 6], [1, 2, 5, 6],
  [0, 2, 3, 5, 6], [0, 2, 3, 4, 5, 6], [0, 1, 2], [0, 1, 2, 3, 4, 5, 6], [0, 1, 2, 3, 5, 6],
];

function display(readout, {
  background = 216, ink = 29, slope = 0, gradient = 0, noise = false, detached = false,
} = {}) {
  const width = 24 + [...readout].reduce((size, glyph) => size + (glyph === "." ? 13 : 43), 0);
  const height = 94;
  const data = new Uint8ClampedArray(width * height * 4);
  function pixel(x, y, value) {
    const index = (y * width + x) * 4;
    const shade = value + Math.round(gradient * x / width);
    data[index] = shade;
    data[index + 1] = shade;
    data[index + 2] = shade;
    data[index + 3] = 255;
  }
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) pixel(x, y, background);
  }
  let start = 10;
  function fill(left, top, right, bottom) {
    for (let x = start + left; x < start + right; x++) {
      const offset = Math.round(slope * (x - width / 2));
      for (let y = 15 + top; y < 15 + bottom; y++) pixel(x, y + offset, ink);
    }
  }
  for (const glyph of readout) {
    if (glyph === ".") {
      fill(1, 57, 7, 63);
      start += 13;
    } else {
      for (const segment of shapes[glyph] ?? []) {
        const [left, top, right, bottom] = segments[segment];
        const inset = detached && (segment === 0 || segment === 3 || segment === 6) ? 2 : 0;
        fill(left + inset, top, right - inset, bottom);
      }
      start += 43;
    }
  }
  if (noise) {
    for (let x = 0; x < width; x += 2) pixel(x, 0, ink);
    for (let x = 3; x < width; x += 13) pixel(x, 8, ink);
  }
  return {data, width, height};
}

test("reads dark LCD digits, an integer, and a narrow leading 1", () => {
  assert.equal(recognizeWeight(display("82.45")), 82.45);
  assert.equal(recognizeWeight(display("106")), 106);
  assert.equal(recognizeWeight(display("117.3")), 117.3);
});

test("reads backlit digits with a small camera tilt", () => {
  assert.equal(recognizeWeight(display("78.9", {background: 22, ink: 225, slope: 0.075})), 78.9);
});

test("groups separated vertical and horizontal LCD segments", () => {
  assert.equal(recognizeWeight(display("72.34", {detached: true})), 72.34);
});

test("reads low-contrast LCD digits with mild uneven illumination and noise", () => {
  assert.equal(recognizeWeight(display("96.5", {
    background: 147, ink: 118, gradient: 13, slope: -0.035, noise: true,
  })), 96.5);
  assert.equal(recognizeWeight(display("101.2", {background: 135, ink: 109, gradient: 8})), 101.2);
});

test("declines flat, weak, out-of-range, or ambiguously punctuated displays", () => {
  assert.equal(recognizeWeight(display("")), null);
  assert.equal(recognizeWeight(display("86.5", {background: 140, ink: 133})), null);
  assert.equal(recognizeWeight(display("351")), null);
  assert.equal(recognizeWeight(display("97..4")), null);
  assert.equal(recognizeWeight(null), null);
});

test("finds a centered low contrast LCD inside a portrait photo of the scale", () => {
  const lcd = display("96.5", {background: 147, ink: 118, gradient: 13});
  const height = 320;
  const data = new Uint8ClampedArray(lcd.width * height * 4).fill(240);
  data.set(lcd.data, (height - lcd.height) / 2 * lcd.width * 4);
  assert.equal(recognizeWeight({data, width: lcd.width, height}), 96.5);
});

test("locates an off-center scale display and returns its crop in input pixels", () => {
  const lcd = display("69.5", {background: 154, ink: 72, slope: -0.035});
  const width = 780;
  const height = 960;
  const data = new Uint8ClampedArray(width * height * 4).fill(192);
  const left = 473;
  const top = 159;
  for (let y = 0; y < lcd.height; y++) {
    const row = y * lcd.width * 4;
    data.set(lcd.data.subarray(row, row + lcd.width * 4), ((top + y) * width + left) * 4);
  }
  const result = analyzeWeight({data, width, height});
  assert.equal(result.value, 69.5);
  assert.equal(result.version, "2");
  assert.equal(result.reason, "");
  const [x, y, cropWidth, cropHeight] = result.crop;
  assert.ok(x >= left && x + cropWidth <= left + lcd.width);
  assert.ok(y >= top && y + cropHeight <= top + lcd.height);
});

test("declines a display with a digit cut off at the edge", () => {
  const lcd = display("69.5");
  const clipped = 23;
  const width = lcd.width - clipped;
  const data = new Uint8ClampedArray(width * lcd.height * 4);
  for (let y = 0; y < lcd.height; y++) {
    const row = y * lcd.width * 4;
    data.set(lcd.data.subarray(row + clipped * 4, row + lcd.width * 4), y * width * 4);
  }
  const result = analyzeWeight({data, width, height: lcd.height});
  assert.equal(result.value, null);
  assert.ok(result.reason);
});
