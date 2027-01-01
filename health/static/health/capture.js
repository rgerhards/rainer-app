"use strict";
(() => {
  const byId = id => document.getElementById(id);
  const kg = byId("kg");
  const previous = Number(byId("previous")?.dataset.kg);
  const difference = byId("difference");
  const format = new Intl.NumberFormat("de-DE", {signDisplay: "exceptZero", maximumFractionDigits: 3});
  const photo = byId("photo");
  const zoom = byId("zoom");
  const canvas = document.querySelector("#preview canvas");
  const ctx = canvas.getContext("2d", {willReadFrequently: true});
  const reading = byId("reading");
  const submit = document.querySelector("#scale [type=submit]");
  let bitmap;

  function compare() {
    const grams = Math.round(Number(kg.value.replace(",", ".")) * 1000) - Number(kg.form.elements.tare_grams.value);
    const value = grams / 1000;
    kg.setCustomValidity(kg.value && value <= 0 ? "Die Anzeige muss größer als der Abzug sein." : "");
    byId("net").textContent = kg.validity.valid && value > 0 ?
      "Gespeichert werden " + value.toLocaleString("de-DE") + " kg" : "";
    const delta = (grams - Math.round(previous * 1000)) / 1000;
    const valid = kg.validity.valid && value > 0 && Number.isFinite(delta);
    const unusual = valid && Math.abs(delta) >= 3;
    difference.classList.toggle("notice", unusual);
    difference.classList.toggle("warning", unusual);
    difference.textContent = valid ? format.format(delta) + " kg zur letzten Messung." +
      (unusual ? " Bitte prüfe besonders das Komma und die Einheit." : "") : "";
  }

  function recognize() {
    if (!bitmap) return;
    const width = bitmap.width / zoom.value;
    const height = bitmap.height / zoom.value;
    const factor = Math.min(1, 960 / Math.max(width, height));
    canvas.width = Math.max(1, Math.round(width * factor));
    canvas.height = Math.max(1, Math.round(height * factor));
    ctx.drawImage(bitmap, (bitmap.width - width) / 2, (bitmap.height - height) / 2,
      width, height, 0, 0, canvas.width, canvas.height);
    byId("preview").hidden = false;
    kg.value = "";
    reading.textContent = "Nicht eindeutig erkannt. Vergrößere die Anzeige oder gib das Gewicht ein.";
    const value = globalThis.recognizeWeight(ctx.getImageData(0, 0, canvas.width, canvas.height));
    if (value !== null) {
      kg.value = String(value).replace(".", ",");
      reading.textContent = "Bitte vergleiche den Vorschlag mit der Anzeige und korrigiere ihn bei Bedarf.";
    }
    compare();
  }

  kg.addEventListener("input", compare);
  compare();
  if (!globalThis.createImageBitmap || !globalThis.recognizeWeight) return;
  byId("camera").hidden = false;
  byId("take").onclick = () => photo.click();
  zoom.onchange = recognize;
  photo.onchange = async () => {
    const file = photo.files[0];
    if (!file) return;
    photo.value = "";
    kg.value = "";
    compare();
    bitmap?.close();
    bitmap = null;
    byId("preview").hidden = true;
    byId("take").disabled = submit.disabled = kg.disabled = true;
    reading.textContent = "Anzeige wird gelesen …";
    document.querySelector("#scale [name=measured_at]").value = new Date().toISOString();
    try {
      bitmap = await createImageBitmap(file);
      zoom.value = 1;
      recognize();
    } catch {
      reading.textContent = "Foto konnte nicht gelesen werden. Bitte gib das Gewicht ein.";
    } finally {
      byId("take").disabled = submit.disabled = kg.disabled = false;
    }
  };
})();
