"use strict";

{
  for (const preview of document.querySelectorAll("[data-task-preview], [data-week-preview]")) {
    const week = preview.dataset.weekPreview;
    const header = week ? "X-Rainer-Week-Preview" : "X-Rainer-Task-Preview";
    const fallback = preview.innerHTML;
    let activeRequest;

    window.addEventListener("pagehide", () => {
      activeRequest?.abort();
      preview.innerHTML = fallback;
    });

    window.addEventListener("pageshow", async () => {
      activeRequest?.abort();
      if (!navigator.onLine) return;
      const request = new AbortController();
      activeRequest = request;
      try {
        const response = await fetch(week || preview.dataset.taskPreview, {
          mode: "same-origin",
          cache: "no-store",
          redirect: "error",
          signal: request.signal,
        });
        if (!response.ok || response.headers.get(header) !== "1") throw new Error();
        const html = await response.text();
        if (request.signal.aborted) return;
        if (!week) {
          preview.innerHTML = html;
          return;
        }
        // Keep the calendar links, focus and any date being edited intact.
        const content = document.createElement("template");
        content.innerHTML = html;
        const days = content.content.querySelectorAll(".home-week__day");
        preview.querySelectorAll(".home-week__day").forEach((day, i) => {
          if (day.matches("a")) day.setAttribute("aria-label", days[i].getAttribute("aria-label"));
          const bar = days[i].querySelector("svg");
          if (bar) day.append(bar);
        });
        preview.querySelector("[data-week-results]").replaceWith(content.content.querySelector("[data-week-results]"));
      } catch {
        if (week && !request.signal.aborted) {
          preview.querySelector("[role=status]").textContent = "Streckendaten sind gerade nicht verfügbar.";
        }
      }
    });
  }
}
