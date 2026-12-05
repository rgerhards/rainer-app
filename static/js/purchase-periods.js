function isValidMonth(input) {
  return input.validity.valid && /^[0-9]{4}-(0[1-9]|1[0-2])$/.test(input.value)
    && !input.value.startsWith("0000");
}

function isValidYear(input) {
  return input.validity.valid && /^[0-9]{1,4}$/.test(input.value);
}

function automatePeriodSelection(controls) {
  const month = controls.querySelector("#monat");
  const year = controls.querySelector("#jahr");
  for (const [input, isValid] of [[month, isValidMonth], [year, isValidYear]]) {
    input.addEventListener("change", () => {
      if (isValid(input)) input.form.requestSubmit();
    });
  }

  const start = controls.querySelector("#von");
  const end = controls.querySelector("#bis");
  const range = start.form;
  const endpoints = [start, end];
  const committed = new Set();
  const keepEndpoint = range.querySelector('button[type="submit"]');

  function checkRangeOrder() {
    const ordered = start.value <= end.value;
    if (!ordered) {
      end.setCustomValidity("Der Endmonat muss auf den Startmonat folgen oder ihm entsprechen.");
      end.reportValidity();
    }
    return ordered;
  }

  function commitEndpoint(input) {
    committed.add(input);
    if (committed.size === 1 && input.value !== input.defaultValue
      && endpoints.every(isValidMonth) && start.value <= end.value) {
      keepEndpoint.textContent = input === start ? "Endmonat beibehalten" : "Startmonat beibehalten";
      keepEndpoint.hidden = false;
    }
    if (endpoints.every((endpoint) => committed.has(endpoint) && isValidMonth(endpoint))
      && endpoints.some((endpoint) => endpoint.value !== endpoint.defaultValue)
      && checkRangeOrder()) {
      committed.clear();
      range.requestSubmit();
    }
  }

  for (const input of endpoints) {
    input.addEventListener("input", () => {
      committed.delete(input);
      keepEndpoint.hidden = true;
      end.setCustomValidity("");
    });
    input.addEventListener("change", () => commitEndpoint(input));
    input.addEventListener("blur", (event) => {
      if (event.relatedTarget) commitEndpoint(input);
    });
  }
  range.addEventListener("submit", (event) => {
    if (!checkRangeOrder()) event.preventDefault();
    committed.clear();
  });

  for (const button of controls.querySelectorAll('button[type="submit"]:not([data-period-switch])')) {
    button.hidden = true;
  }
}

const periodControls = document.querySelector(".purchase-period-controls");
if (periodControls && typeof HTMLFormElement.prototype.requestSubmit === "function") {
  automatePeriodSelection(periodControls);
}
