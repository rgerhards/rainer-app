(() => {
  const controls = document.querySelector("[data-task-voice]");
  const textForm = document.querySelector("#voice-text-form");
  const recordButton = document.querySelector("#voice-record");
  const fileButton = document.querySelector("#voice-file-send");
  const discardButton = document.querySelector("#voice-discard");
  const removeFile = document.querySelector("#voice-file-discard");
  const live = document.querySelector("#voice-live");
  const timer = document.querySelector("#voice-timer");
  const level = document.querySelector("#voice-level");
  const sendButton = document.querySelector("#voice-send");
  const micIcon = document.querySelector("#voice-mic-icon");
  const stopIcon = document.querySelector("#voice-stop-icon");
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
  let stopAction;
  let transcriptionMs;
  let awaitingMicrophone = false;
  let processing = false;

  function showRecording(stream) {
    const started = performance.now();
    live.hidden = false;
    timer.textContent = "0:00";
    let context, analyser, samples;
    try {
      context = new AudioContext();
      analyser = context.createAnalyser();
      analyser.fftSize = 1024;
      samples = new Float32Array(analyser.fftSize);
      context.createMediaStreamSource(stream).connect(analyser);
      context.resume().catch(() => {});
    } catch {
      // Recording and elapsed time also work without Web Audio.
      analyser = null;
    }
    const tick = window.setInterval(() => {
      const seconds = Math.floor(Math.min(maxDurationMs, performance.now() - started) / 1000);
      const label = `0:${String(seconds).padStart(2, "0")}`;
      if (timer.textContent !== label) timer.textContent = label;
      if (!analyser || context.state !== "running") {
        level.hidden = true;
        return;
      }
      analyser.getFloatTimeDomainData(samples);
      let sum = 0;
      for (const sample of samples) sum += sample * sample;
      // Scale the input's RMS amplitude logarithmically over the top 60 dB.
      const db = 10 * Math.log10(Math.max(1e-6, sum / samples.length));
      level.value = Math.max(level.value * 0.65, (db + 60) * 100 / 60);
      level.hidden = false;
    }, window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 250 : 80);
    return () => {
      window.clearInterval(tick);
      live.hidden = true;
      level.hidden = true;
      level.value = 0;
      context?.close().catch(() => {});
    };
  }

  function updateControls() {
    const capturingAudio = awaitingMicrophone || Boolean(recorder);
    const stopping = recorder?.state === "inactive";
    const recordLabel = recorder ? "Stoppen und transkribieren" : clip ? "Aufnahme transkribieren" : "Aufnahme starten";
    const sendLabel = recorder || clip ? "Aufnahme zur Prüfung senden" : "Zur Prüfung senden";
    recordButton.setAttribute("aria-label", recordLabel);
    recordButton.title = recordLabel;
    recordButton.setAttribute("aria-pressed", String(Boolean(recorder)));
    sendButton.setAttribute("aria-label", sendLabel);
    sendButton.title = sendLabel;
    micIcon.toggleAttribute("hidden", Boolean(recorder));
    stopIcon.toggleAttribute("hidden", !recorder);
    recordButton.disabled = awaitingMicrophone || processing || stopping;
    sendButton.disabled = awaitingMicrophone || processing || stopping || !(recorder || clip || transcript.value.trim());
    discardButton.hidden = !clip && !recorder;
    discardButton.disabled = processing || stopping;
    removeFile.hidden = !audioInput.files.length;
    removeFile.disabled = capturingAudio || processing;
    audioInput.disabled = capturingAudio || processing;
    recordedOn.readOnly = capturingAudio || processing;
    fileButton.disabled = capturingAudio || processing || Boolean(clip) || !audioInput.files.length;
    transcript.readOnly = processing;
  }

  recordButton.hidden = !format;
  if (!format) {
    recordingStatus.textContent = "Die Mikrofonaufnahme ist hier nicht verfügbar. Du kannst eine Audiodatei auswählen.";
  }
  controls.hidden = false;
  updateControls();

  function finishRecording(action) {
    if (recorder?.state !== "recording") return;
    stopAction = action;
    recorder.stop();
    updateControls();
  }

  recordButton.addEventListener("click", async () => {
    if (recorder) {
      finishRecording("transcribe");
      return;
    }
    if (clip) {
      transcribe(clip);
      return;
    }
    if (!checkDate()) return;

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
      let hideRecording;
      let failed = false;
      let leaving = false;

      function stopTracks() {
        window.clearTimeout(timeout);
        hideRecording?.();
        hideRecording = undefined;
        for (const track of stream.getTracks()) track.stop();
        window.removeEventListener("pagehide", abandon);
      }

      function abandon() {
        leaving = true;
        stopTracks();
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
        updateControls();

        if (leaving || stopAction === "discard") {
          chunks.length = 0;
          recordingStatus.textContent = leaving ? "" : "Aufnahme verworfen.";
          if (!leaving) recordButton.focus();
          return;
        }
        const recording = new File(chunks, `aufnahme.${format.extension}`, { type: current.mimeType || format.type });
        if (failed || !recording.size) {
          recordingStatus.textContent = "Die Aufnahme ist fehlgeschlagen. Du kannst es erneut versuchen oder eine Datei auswählen.";
        } else if (recording.size > maxBytes) {
          recordingStatus.textContent = "Die Aufnahme ist größer als 2 MB. Versuche eine kürzere Aufnahme.";
        } else {
          clip = recording;
          if (stopAction) {
            transcribe(clip, stopAction === "review");
          } else {
            recordingStatus.textContent = "Aufnahme beendet. Du kannst sie transkribieren, zur Prüfung senden oder verwerfen.";
          }
        }
        updateControls();
      });

      current.start();
      recorder = current;
      stopAction = undefined;
      invalidateResult();
      window.addEventListener("pagehide", abandon);
      timeout = window.setTimeout(() => finishRecording(), maxDurationMs);
      hideRecording = showRecording(stream);
      recordingStatus.textContent = "Aufnahme läuft. Sie endet nach spätestens 20 Sekunden.";
    } catch {
      for (const track of stream?.getTracks() ?? []) track.stop();
      recordingStatus.textContent = "Das Mikrofon konnte nicht geöffnet werden. Prüfe die Berechtigung oder wähle eine Audiodatei.";
    } finally {
      awaitingMicrophone = false;
      updateControls();
    }
  });

  discardButton.addEventListener("click", () => {
    if (recorder) {
      finishRecording("discard");
      return;
    }
    clip = undefined;
    recordingStatus.textContent = "Aufnahme verworfen.";
    error.textContent = "";
    updateControls();
    recordButton.focus();
  });

  audioInput.addEventListener("change", updateControls);
  removeFile.addEventListener("click", () => {
    audioInput.value = "";
    error.textContent = "";
    recordingStatus.textContent = "Dateiauswahl entfernt. Die Originaldatei bleibt auf deinem Gerät.";
    updateControls();
    audioInput.focus();
  });
  fileButton.addEventListener("click", () => transcribe(audioInput.files[0]));

  function invalidateResult() {
    if (!result.hidden) {
      result.hidden = true;
      saveButton.disabled = true;
      status.textContent = "";
    }
  }

  transcript.addEventListener("input", () => {
    transcriptionMs = undefined;
    invalidateResult();
    updateControls();
  });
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
    draftForm.elements.namedItem("repeat_days").value = draft.repeat_days || "";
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

  function checkDate() {
    if (recordedOn.validity.valid) return true;
    recordedOn.closest("details").open = true;
    return recordedOn.reportValidity();
  }

  async function request(values, message) {
    const payload = new FormData();
    payload.set("csrfmiddlewaretoken", textForm.elements.namedItem("csrfmiddlewaretoken").value);
    payload.set("recorded_on", recordedOn.value);
    for (const [field, value] of Object.entries(values)) payload.set(field, value);
    try {
      const response = await fetch(textForm.action, {
        method: "POST",
        headers: { Accept: "application/json" },
        body: payload,
      });
      const data = await response.json().catch(() => null);
      if (response.ok && typeof data?.text === "string" && data.text.trim()) return data;
      error.textContent = data?.error || message;
    } catch {
      error.textContent = "Die Verbindung ist fehlgeschlagen. Versuche es erneut.";
    }
    return null;
  }

  function setProcessing(message) {
    processing = true;
    invalidateResult();
    error.textContent = "";
    recordingStatus.textContent = "";
    status.textContent = message;
    updateControls();
  }

  async function transcribe(audio, review = false) {
    if (!audio || !checkDate()) return;
    if (audio.size > maxBytes) {
      error.textContent = "Die Audiodatei ist größer als 2 MB.";
      return;
    }
    setProcessing("Aufnahme wird transkribiert …");
    const data = await request({ audio, mode: "transcribe" }, "Die Aufnahme konnte nicht transkribiert werden.");
    processing = false;
    status.textContent = "";
    if (data) {
      const existing = transcript.value.trimEnd();
      transcript.value = existing ? `${existing}\n${data.text.trim()}` : data.text.trim();
      transcriptionMs = data.asr_ms;
      if (audio === clip) clip = undefined;
      else audioInput.value = "";
      if (transcript.value.length > 500) {
        error.textContent = "Kürze den ergänzten Aufgabentext auf höchstens 500 Zeichen.";
      } else {
        const duration = Number.isFinite(transcriptionMs) ? ` (${milliseconds.format(transcriptionMs)} ms)` : "";
        recordingStatus.textContent = `Diktat ergänzt${duration}.`;
        if (review) {
          evaluateText();
          return;
        }
      }
      transcript.focus();
    } else if (clip) {
      recordingStatus.textContent = "Die Aufnahme ist für einen erneuten Versuch verfügbar.";
    }
    updateControls();
  }

  async function evaluateText() {
    if (!checkDate()) return;
    const text = transcript.value.trim();
    if (!text || text.length > 500) {
      error.textContent = "Gib einen Aufgabentext mit 1 bis 500 Zeichen ein.";
      transcript.focus();
      return;
    }
    setProcessing("Aufgabenvorschlag wird erstellt …");
    const data = await request({ text }, "Die Auswertung ist fehlgeschlagen. Versuche es erneut.");
    if (data?.task) {
      resultTitle.textContent = data.task.titel || "Kein Titel erkannt";
      resultReminder.textContent = data.task.erinnerung || "Keine Erinnerung erkannt";
      resultDue.textContent = data.task.frist || "Keine Frist erkannt";

      const timings = [];
      if (Number.isFinite(transcriptionMs)) timings.push(`Transkription: ${milliseconds.format(transcriptionMs)} ms`);
      if (Number.isFinite(data.llm_ms)) timings.push(`Aufgabenvorschlag: ${milliseconds.format(data.llm_ms)} ms`);
      resultTimings.textContent = timings.join(" · ");
      showDraft(data.draft);
      result.hidden = false;
      status.textContent = "Der Aufgabenvorschlag ist bereit.";
      resultHeading.focus();
    } else {
      status.textContent = "";
      if (data) error.textContent = "Die Auswertung konnte keinen Aufgabenvorschlag erstellen.";
    }
    processing = false;
    updateControls();
  }

  textForm.addEventListener("submit", (event) => {
    event.preventDefault();
    if (sendButton.disabled) return;
    if (recorder) finishRecording("review");
    else if (clip) transcribe(clip, true);
    else evaluateText();
  });
})();
