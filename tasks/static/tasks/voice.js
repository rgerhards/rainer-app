(() => {
  const controls = document.querySelector("[data-task-voice]");
  const audioForm = document.querySelector("#voice-audio-form");
  const textForm = document.querySelector("#voice-text-form");
  const recordButton = document.querySelector("#voice-record");
  const audioButton = audioForm.querySelector('button[type="submit"]');
  const textButton = textForm.querySelector('button[type="submit"]');
  const audioInput = document.querySelector("#voice-audio");
  const transcript = document.querySelector("#voice-text");
  const recordingStatus = document.querySelector("#voice-record-status");
  const status = document.querySelector("#voice-status");
  const error = document.querySelector("#voice-error");
  const result = document.querySelector("#voice-result");
  const resultTitle = document.querySelector("#voice-result-title");
  const resultReminder = document.querySelector("#voice-result-reminder");
  const resultDue = document.querySelector("#voice-result-due");
  const resultTimings = document.querySelector("#voice-result-timings");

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
    }
    updateControls();
  });

  transcript.addEventListener("input", () => {
    if (!result.hidden) {
      result.hidden = true;
      status.textContent = "";
    }
  });

  async function submit(form, payload, fromAudio) {
    processing = true;
    result.hidden = true;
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
      result.hidden = false;
      status.textContent = "Der Aufgabenvorschlag ist bereit.";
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
    if (textButton.disabled) return;
    const text = transcript.value.trim();
    if (!text || text.length > 500) {
      error.textContent = "Gib einen Aufgabentext mit 1 bis 500 Zeichen ein.";
      transcript.focus();
      return;
    }
    const payload = new FormData(textForm);
    payload.set("text", text);
    submit(textForm, payload, false);
  });
})();
