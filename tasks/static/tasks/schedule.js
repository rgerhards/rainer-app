(() => {
  const mode = document.querySelector("#id_reminder_mode");
  const reminder = document.querySelector("#id_remind_at");
  const due = document.querySelector("#id_due");
  function showReminder() {
    const custom = mode.value === "custom";
    reminder.closest(".task-field").hidden = !custom;
    reminder.disabled = !custom;
    reminder.required = custom;
    if (custom && !reminder.value && due.value) {
      const [day, clock] = due.value.split("T");
      reminder.value = day + "T" + (clock || document.querySelector("#id_due_time")?.value || "09:00");
    }
  }
  mode.addEventListener("change", showReminder);
  showReminder();

  const probe = document.createElement("input");
  probe.type = "datetime-local";
  if (probe.type !== "datetime-local") return;

  for (const row of document.querySelectorAll("[data-schedule]")) {
    const key = row.dataset.schedule;
    const date = row.querySelector('input[type="date"]');
    const time = row.querySelector('input[type="time"]');
    if (!date || !time || row.querySelector(".errorlist") || (time.value && !date.value)) continue;

    const label = document.createElement("label");
    label.className = "task-with-time";
    const toggle = document.createElement("input");
    toggle.type = "checkbox";
    toggle.setAttribute("aria-label", key === "due" ? "Fälligkeit mit Uhrzeit" : "Wiedervorlage mit Uhrzeit");
    toggle.checked = Boolean(time.value);
    label.append(toggle, "Mit Uhrzeit");
    let clock = time.value || "09:00";
    time.closest(".task-field").replaceWith(label);

    function update() {
      const [day, previous] = date.value.split("T");
      if (previous) clock = previous;
      date.type = toggle.checked ? "datetime-local" : "date";
      date.name = toggle.checked ? key + "_at" : key;
      date.value = toggle.checked && day ? day + "T" + clock : day;
    }
    toggle.addEventListener("change", () => {
      update();
      date.focus();
    });
    update();
  }
})();
