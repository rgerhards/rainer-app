"use strict";

const productOptions = document.getElementById("purchase-product-options");
if (productOptions instanceof HTMLTemplateElement) {
  for (const details of document.querySelectorAll("details[data-lazy-mapping]")) {
    const formTemplate = details.querySelector("template");
    const fallbackLink = details.querySelector("a");

    function showMappingForm() {
      if (!details.open) return;

      const form = formTemplate.content.cloneNode(true);
      const select = form.querySelector('select[name="product"]');
      select.append(productOptions.content.cloneNode(true));
      select.value = details.dataset.currentProduct;
      formTemplate.replaceWith(form);
      fallbackLink.remove();
      details.removeEventListener("toggle", showMappingForm);
    }

    details.addEventListener("toggle", showMappingForm);
    showMappingForm();
  }
}
