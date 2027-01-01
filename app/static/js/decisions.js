(() => {
  // Changing the run selector reloads the list with the same filters and the
  // chosen run; the selector lives in the results fragment and is associated
  // with the live filter form through its `form` attribute.
  document.addEventListener("change", (event) => {
    const select = event.target.closest("[data-run-select]");
    if (!select) return;
    const formId = select.getAttribute("form");
    const form = formId ? document.getElementById(formId) : select.closest("form");
    if (!form) return;
    const params = new URLSearchParams();
    new FormData(form).forEach((value, key) => {
      const text = String(value).trim();
      if (text && key !== "partial" && key !== "page") params.append(key, text);
    });
    const url = new URL(form.action, window.location.origin);
    url.search = params.toString();
    window.location.assign(url.toString());
  });

  // Live character counter of the review note (the rule form has its own).
  document.querySelectorAll("[data-char-input]").forEach((input) => {
    if (input.closest("[data-rule-form]")) return;
    const scope = input.closest("form") || document;
    const counter = scope.querySelector("[data-char-count]");
    if (!counter) return;
    const update = () => { counter.textContent = `${input.value.length} / 500`; };
    input.addEventListener("input", update);
  });
})();
