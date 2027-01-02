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

  const form = byId("scale");
  const photoStatus = byId("photo-status");
  let attempt;
  let sending = false;

  function recognize() {
    if (!bitmap) return;
    const width = Math.max(1, Math.round(bitmap.width / zoom.value));
    const height = Math.max(1, Math.round(bitmap.height / zoom.value));
    const x = Math.floor((bitmap.width - width) / 2);
    const y = Math.floor((bitmap.height - height) / 2);
    canvas.width = width;
    canvas.height = height;
    ctx.drawImage(bitmap, x, y, width, height, 0, 0, width, height);
    byId("preview").hidden = false;
    kg.value = "";
    let result;
    try {
      result = globalThis.analyzeWeight(ctx.getImageData(0, 0, width, height));
    } catch {
      result = {value: null, crop: null, version: "2", reason: "Fehler bei der Ziffernerkennung"};
    }
    const {value, crop, reason, version} = result;
    const area = crop ? [x + crop[0], y + crop[1], crop[2], crop[3]] : null;
    attempt.result = {detected: value === null ? "" : String(value), crop: area, reason, version};
    if (area) {
      // Show the exact region that led to the suggestion.
      canvas.width = area[2];
      canvas.height = area[3];
      ctx.drawImage(bitmap, ...area, 0, 0, canvas.width, canvas.height);
    }
    reading.textContent = "Nicht eindeutig erkannt. Bitte prüfe den Ausschnitt oder gib das Gewicht ein.";
    if (value !== null) {
      kg.value = String(value).replace(".", ",");
      reading.textContent = "Bitte vergleiche den Vorschlag mit der Anzeige und korrigiere ihn bei Bedarf.";
    }
    compare();
  }

  async function upload(item, confirmed) {
    if (!item.photo) return false;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(byId("camera").dataset.upload, {
        method: "POST", redirect: "error", signal: controller.signal,
        headers: {"Content-Type": "application/json", "X-CSRFToken": form.elements.csrfmiddlewaretoken.value},
        body: JSON.stringify({...item.result, client_id: item.id, measured_at: item.time,
          photo: item.photo, confirmed}),
      });
      return response.ok && (await response.json()).saved === true;
    } catch {
      return false;
    } finally {
      clearTimeout(timeout);
    }
  }

  kg.addEventListener("input", compare);
  compare();
  if (!globalThis.createImageBitmap || !globalThis.analyzeWeight) return;
  byId("camera").hidden = false;
  byId("take").onclick = () => photo.click();
  zoom.onchange = recognize;
  photo.onchange = async () => {
    const file = photo.files[0];
    if (!file) return;
    photo.value = "";
    kg.value = "";
    compare();
    bitmap = attempt = null;
    photoStatus.textContent = "";
    byId("preview").hidden = true;
    byId("take").disabled = submit.disabled = kg.disabled = true;
    reading.textContent = "Anzeige wird gelesen …";
    form.elements.measured_at.value = new Date().toISOString();
    try {
      const original = await createImageBitmap(file);
      const factor = Math.min(1, 1600 / Math.max(original.width, original.height));
      bitmap = document.createElement("canvas");
      bitmap.width = Math.max(1, Math.round(original.width * factor));
      bitmap.height = Math.max(1, Math.round(original.height * factor));
      bitmap.getContext("2d").drawImage(original, 0, 0, bitmap.width, bitmap.height);
      original.close();
      // Keep the full field of view, stripping EXIF and location metadata.
      let jpeg = bitmap.toDataURL("image/jpeg", 0.9).split(",")[1];
      if (jpeg.length > 2796200) jpeg = bitmap.toDataURL("image/jpeg", 0.72).split(",")[1];
      const item = {id: crypto.randomUUID(), time: form.elements.measured_at.value, photo: jpeg};
      attempt = item;
      zoom.value = 1;
      recognize();
      item.pending = upload(item, "");
      item.pending.then(saved => {
        if (attempt === item && !saved) photoStatus.textContent =
          "Das Foto konnte nicht gespeichert werden. Beim Übernehmen versuchen wir es erneut.";
      });
    } catch {
      attempt = null;
      reading.textContent = "Foto konnte nicht gelesen werden. Bitte gib das Gewicht ein.";
    } finally {
      byId("take").disabled = submit.disabled = kg.disabled = false;
    }
  };

  form.addEventListener("submit", async event => {
    if (!attempt) return;
    event.preventDefault();
    if (sending) return;
    sending = true;
    const item = attempt;
    kg.readOnly = true;
    zoom.disabled = submit.disabled = byId("take").disabled = true;
    photoStatus.textContent = "Foto wird gespeichert …";
    await item.pending;
    const saved = await upload(item, kg.value.replace(",", "."));
    if (!saved) {
      const warning = document.createElement("input");
      warning.type = "hidden";
      warning.name = "photo_error";
      warning.value = "1";
      form.append(warning);
    }
    HTMLFormElement.prototype.submit.call(form);
  });
})();
