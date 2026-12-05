const merchantSelect = document.querySelector("#merchant-filter");
if (merchantSelect) {
  const form = merchantSelect.form;
  merchantSelect.addEventListener("change", () => form.requestSubmit());
  form.querySelector('button[type="submit"]').hidden = true;
}
