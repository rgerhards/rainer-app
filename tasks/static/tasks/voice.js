(() => {
  const controls = document.querySelector("[data-task-voice]");
  const audioForm = document.querySelector("#voice-audio-form");
  const textForm = document.querySelector("#voice-text-form");
  const recordButton = document.querySelector("#voice-record");
  const audioButton = audioForm.querySelector('button[type="submit"]');
  const textButton = textForm.querySelector('button[type="submit"]');
  const audioInput = document.querySelector("#voice-audio");
  const recordedOn = document.querySelector("#voice-recorded-on");
  const transcript = document.querySelector("#voice-text");
  const recordingStatus = document.querySelector("#voice-record-status");
  const status = document.querySelector("#voice-status");
  const error = document.querySelector("#voice-error");
  const result = document.querySelector("#voice-result");
  const resultHeading = document.querySelector("#voice-result-heading");
  const resultSummary = document.querySelector("#voice-result-summary");
  const resultTitle = document.querySelector("#voice-result-title");
  const resultReminder = document.querySelector("#voice-result-reminder");
  const resultDue = document.querySelector("#voice-result-due");
  const resultTimings = document.querySelector("#voice-result-timings");
  const draftForm = document.querySelector("#voice-draft-form");
  const draftWarning = document.querySelector("#voice-draft-warning");
  const saveButton = draftForm.querySelector('button[type="submit"]');

  const maxBytes = 2 * 1024 * 1024;
  const maxDurationMs = 20_000;
  const formats = [
    { type: "audio/webm;codecs=opus", extension: "webm" },
    { type: "audio/ogg;codecs=opus", extension: "ogg" },
    { type: "audio/mp4", extension: "mp4" },
  ];
  const format = navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined"
    ? formats.find(({ type }) => MediaRecorder.isTypeSupported(type))
    : undefined;
  const milliseconds = new Intl.NumberFormat("de-DE", { maximumFractionDigits: 0 });

  let clip;
  let recorder;
  let awaitingMicrophone = false;
  let processing = false;

  function updateControls() {
    const capturingAudio = awaitingMicrophone || Boolean(recorder);
    recordButton.disabled = awaitingMicrophone || processing;
    audioInput.disabled = capturingAudio || processing;
    recordedOn.readOnly = capturingAudio || processing;
    audioButton.disabled = capturingAudio || processing || !(clip || audioInput.files.length);
    textButton.disabled = capturingAudio || processing;
    transcript.readOnly = processing;
  }

  recordButton.hidden = !format;
  if (!format) {
    recordingStatus.textContent = "Die Mikrofonaufnahme ist hier nicht verfügbar. Du kannst eine Audiodatei auswählen.";
  }
  controls.hidden = false;

  recordButton.addEventListener("click", async () => {
    if (recorder) {
      if (recorder.state === "recording") recorder.stop();
      return;
    }

    let stream;
    awaitingMicrophone = true;
    recordingStatus.textContent = "Warte auf den Mikrofonzugriff …";
    error.textContent = "";
    updateControls();

    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const current = new MediaRecorder(stream, { mimeType: format.type });
      const chunks = [];
      let timeout;
      let failed = false;

      function stopTracks() {
        window.clearTimeout(timeout);
        for (const track of stream.getTracks()) track.stop();
        window.removeEventListener("pagehide", stopTracks);
      }

      current.addEventListener("dataavailable", (event) => {
        if (event.data.size) chunks.push(event.data);
      });
      current.addEventListener("error", () => {
        failed = true;
        stopTracks();
      });
      current.addEventListener("stop", () => {
        stopTracks();
        recorder = undefined;
        recordButton.textContent = "Aufnahme starten";

        const recording = new Blob(chunks, { type: current.mimeType || format.type });
        if (failed || !recording.size) {
          recordingStatus.textContent = "Die Aufnahme ist fehlgeschlagen. Du kannst es erneut versuchen oder eine Datei auswählen.";
        } else if (recording.size > maxBytes) {
          recordingStatus.textContent = "Die Aufnahme ist größer als 2 MB. Versuche eine kürzere Aufnahme.";
        } else {
          clip = recording;
          recordingStatus.textContent = "Die Aufnahme ist bereit zur Auswertung.";
        }
        updateControls();
      });

      current.start();
      recorder = current;
      clip = undefined;
      audioInput.value = "";
      recordedOn.value = recordedOn.defaultValue;
      invalidateResult();
      window.addEventListener("pagehide", stopTracks);
      timeout = window.setTimeout(() => {
        if (current.state === "recording") current.stop();
      }, maxDurationMs);
      recordButton.textContent = "Aufnahme beenden";
      recordingStatus.textContent = "Aufnahme läuft. Sie endet spätestens nach 20 Sekunden.";
    } catch {
      for (const track of stream?.getTracks() ?? []) track.stop();
      recordingStatus.textContent = "Das Mikrofon konnte nicht geöffnet werden. Prüfe die Berechtigung oder wähle eine Audiodatei.";
    } finally {
      awaitingMicrophone = false;
      updateControls();
    }
  });

  audioInput.addEventListener("change", () => {
    if (audioInput.files.length) {
      clip = undefined;
      if (format) recordingStatus.textContent = "";
      invalidateResult();
    }
    updateControls();
  });

  function invalidateResult() {
    if (!result.hidden) {
      result.hidden = true;
      saveButton.disabled = true;
      status.textContent = "";
    }
  }

  transcript.addEventListener("input", invalidateResult);
  recordedOn.addEventListener("input", invalidateResult);

  function showDraft(draft) {
    const title = draftForm.elements.namedItem("title");
    const hasDraft = Boolean(title && typeof draft?.title === "string" && draft.title.trim());
    resultSummary.hidden = hasDraft;
    draftForm.hidden = !hasDraft;
    saveButton.disabled = !hasDraft;
    if (!hasDraft) return;

    draftForm.reset();
    title.value = draft.title;
    const due = draftForm.querySelector("#id_due");
    const dueTime = draftForm.querySelector("#id_due_time");
    const withTime = draftForm.querySelector('[data-schedule="due"] input[type="checkbox"]');
    const day = draft.due || "";
    const clock = draft.due_time || "";
    if (withTime) {
      withTime.checked = Boolean(day && clock);
      withTime.dispatchEvent(new Event("change"));
      due.value = withTime.checked ? `${day}T${clock}` : day;
    } else {
      due.value = day;
      dueTime.value = clock;
    }

    const mode = draftForm.elements.namedItem("reminder_mode");
    const reminder = draftForm.elements.namedItem("remind_at");
    mode.value = draft.reminder_mode || "off";
    mode.dispatchEvent(new Event("change"));
    reminder.value = draft.remind_at || "";
    draftWarning.textContent = draft.warning || "";
    draftWarning.hidden = !draftWarning.textContent;
    draftForm.querySelector("details").open = true;
  }

  draftForm.addEventListener("submit", (event) => {
    if (result.hidden || draftForm.hidden || saveButton.disabled) {
      event.preventDefault();
    } else {
      saveButton.disabled = true;
    }
  });

  window.addEventListener("pageshow", ({ persisted }) => {
    if (persisted && saveButton.disabled) invalidateResult();
  });

  async function submit(form, payload, fromAudio) {
    processing = true;
    invalidateResult();
    error.textContent = "";
    status.textContent = fromAudio ? "Audio wird ausgewertet …" : "Text wird ausgewertet …";
    updateControls();

    try {
      const response = await fetch(form.action, {
        method: "POST",
        headers: { Accept: "application/json" },
        body: payload,
      });
      const data = await response.json().catch(() => null);
      if (!response.ok || !data?.task || typeof data.text !== "string") {
        error.textContent = data?.error || "Die Auswertung ist fehlgeschlagen. Versuche es erneut.";
        return;
      }

      transcript.value = data.text;
      resultTitle.textContent = data.task.titel || "Kein Titel erkannt";
      resultReminder.textContent = data.task.erinnerung || "Keine Erinnerung erkannt";
      resultDue.textContent = data.task.frist || "Keine Frist erkannt";

      const timings = [];
      if (fromAudio && Number.isFinite(data.asr_ms)) timings.push(`Transkription: ${milliseconds.format(data.asr_ms)} ms`);
      if (Number.isFinite(data.llm_ms)) timings.push(`Aufgabenvorschlag: ${milliseconds.format(data.llm_ms)} ms`);
      resultTimings.textContent = timings.join(" · ");
      showDraft(data.draft);
      result.hidden = false;
      status.textContent = "Der Aufgabenvorschlag ist bereit.";
      resultHeading.focus();
    } catch {
      error.textContent = "Die Verbindung zur Auswertung konnte nicht hergestellt werden. Versuche es erneut.";
    } finally {
      if (result.hidden) status.textContent = "";
      processing = false;
      updateControls();
    }
  }

  audioForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const selectedAudio = clip || audioInput.files[0];
    if (audioButton.disabled || !selectedAudio) return;
    if (selectedAudio.size > maxBytes) {
      error.textContent = "Die Audiodatei ist größer als 2 MB.";
      return;
    }
    const payload = new FormData(audioForm);
    if (clip) payload.set("audio", clip, `aufnahme.${format.extension}`);
    submit(audioForm, payload, true);
  });

  textForm.addEventListener("submit", (event) => {
    event.preventDefault();
    if (textButton.disabled || !recordedOn.reportValidity()) return;
    const text = transcript.value.trim();
    if (!text || text.length > 500) {
      error.textContent = "Gib einen Aufgabentext mit 1 bis 500 Zeichen ein.";
      transcript.focus();
      return;
    }
    const payload = new FormData(textForm);
    payload.set("text", text);
    payload.set("recorded_on", recordedOn.value);
    submit(textForm, payload, false);
  });
})();
