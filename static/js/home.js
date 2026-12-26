"use strict";

{
  const preview = document.querySelector("[data-task-preview]");
  if (preview) {
    const fallback = preview.innerHTML;
    let activeRequest;

    window.addEventListener("pagehide", () => {
      activeRequest?.abort();
      preview.innerHTML = fallback;
    });

    window.addEventListener("pageshow", async () => {
      activeRequest?.abort();
      const request = new AbortController();
      activeRequest = request;
      try {
        const response = await fetch(preview.dataset.taskPreview, {
          mode: "same-origin",
          cache: "no-store",
          redirect: "error",
          signal: request.signal,
        });
        if (response.ok && response.headers.get("X-Rainer-Task-Preview") === "1") {
          const html = await response.text();
          if (!request.signal.aborted) preview.innerHTML = html;
        }
      } catch {
        // The task list remains available as a link when the preview cannot load.
      }
    });
  }
}
