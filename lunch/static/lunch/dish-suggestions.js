for (const suggestions of document.querySelectorAll("[data-dish-suggestions]")) {
  const meal = document.getElementById(suggestions.dataset.mealField);
  if (!meal) continue;

  for (const button of suggestions.querySelectorAll("[data-dish-name]")) {
    button.addEventListener("click", () => {
      meal.value = button.dataset.dishName;
      meal.focus();
    });
  }

  const picker = suggestions.querySelector("select");
  if (picker) {
    picker.addEventListener("change", () => {
      if (picker.value) meal.value = picker.value;
    });
    meal.addEventListener("input", () => {
      picker.value = "";
    });
  }

  suggestions.hidden = false;
}
