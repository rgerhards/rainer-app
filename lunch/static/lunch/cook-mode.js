// Keeps the screen on while cooking, where the browser supports the Screen Wake Lock API.
const toggle = document.querySelector("[data-wake-lock]");
const status = document.querySelector("[data-wake-lock-status]");
if (toggle && "wakeLock" in navigator) {
  let lock = null;
  let wanted = false;

  const show = (active, message) => {
    toggle.setAttribute("aria-pressed", String(active));
    toggle.textContent = active ? "Bildschirm bleibt an" : "Bildschirm anlassen";
    if (status) status.textContent = message || "";
  };

  const acquire = async (silent = false) => {
    try {
      lock = await navigator.wakeLock.request("screen");
      lock.addEventListener("release", () => {
        lock = null;
        if (!wanted) show(false);
      });
      show(true);
    } catch (error) {
      wanted = false;
      show(false, silent ? "" : "Der Bildschirm kann hier nicht angelassen werden.");
    }
  };

  toggle.addEventListener("click", async () => {
    wanted = !wanted;
    if (wanted) {
      await acquire();
    } else if (lock) {
      await lock.release();
      show(false);
    }
  });

  document.addEventListener("visibilitychange", () => {
    if (wanted && !lock && document.visibilityState === "visible") acquire(true);
  });

  toggle.hidden = false;
  wanted = true;
  acquire(true);
}
