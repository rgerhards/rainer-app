const existing = document.querySelector("#id_existing");
if (existing) {
  const update = () => {
    document.querySelector("#new-place").hidden = Boolean(existing.value);
    for (const option of document.querySelectorAll("#apartments option")) {
      option.disabled = option.dataset.place !== existing.value;
    }
  };
  existing.addEventListener("change", update);
  update();
}

const add = document.querySelector("#add-item");
if (add) {
  const count = document.querySelector("#id_items-TOTAL_FORMS");
  const list = document.querySelector("#invoice-items");
  const template = document.querySelector("#empty-item");
  add.hidden = count.value >= 100;
  add.addEventListener("click", () => {
    list.insertAdjacentHTML("beforeend", template.innerHTML.replaceAll("__prefix__", count.value));
    count.value = Number(count.value) + 1;
    list.lastElementChild.querySelector('input[type="text"]').focus();
    add.hidden = count.value >= 100;
  });
}
