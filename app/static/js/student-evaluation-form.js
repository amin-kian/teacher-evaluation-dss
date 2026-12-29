(() => {
  // Student answer form: keep a draft per evaluation for this browser tab, show
  // how many questions are answered and mark each question as answered or not.
  const persianDigits = (value) => String(value).replace(/\d/g, (digit) => "۰۱۲۳۴۵۶۷۸۹"[digit]);

  function initForm(form) {
    const key = form.dataset.storageKey;
    const cards = Array.from(form.querySelectorAll("[data-question]"));
    const progress = form.querySelector("[data-form-progress]");
    if (!key || !cards.length) return;

    const radiosOf = (card) => Array.from(card.querySelectorAll('input[type="radio"]'));
    const checkedOf = (card) => card.querySelector('input[type="radio"]:checked');

    const readDraft = () => {
      try {
        const parsed = JSON.parse(window.sessionStorage.getItem(key) || "{}");
        return parsed && typeof parsed === "object" ? parsed : {};
      } catch (error) {
        return {};
      }
    };

    const writeDraft = () => {
      const draft = {};
      cards.forEach((card) => {
        const checked = checkedOf(card);
        if (checked) draft[card.dataset.question] = checked.value;
      });
      try {
        if (Object.keys(draft).length) window.sessionStorage.setItem(key, JSON.stringify(draft));
        else window.sessionStorage.removeItem(key);
      } catch (error) {
        /* storage unavailable: the draft simply is not remembered */
      }
    };

    const update = () => {
      let answered = 0;
      cards.forEach((card) => {
        const checked = Boolean(checkedOf(card));
        if (checked) answered += 1;
        const state = card.querySelector("[data-question-state]");
        if (!state) return;
        state.dataset.state = checked ? "saved" : "pending";
        state.textContent = checked ? "پاسخ این سؤال انتخاب شد." : "این سؤال بی‌پاسخ است.";
      });
      if (progress) {
        progress.textContent = `${persianDigits(answered)} از ${persianDigits(cards.length)} سؤال پاسخ داده شد.`;
      }
    };

    // A draft never overrides answers the server already sent back.
    const restore = () => {
      const draft = readDraft();
      Object.entries(draft).forEach(([question, option]) => {
        const card = cards.find((item) => item.dataset.question === question);
        if (!card || checkedOf(card)) return;
        const radio = radiosOf(card).find((input) => input.value === String(option));
        if (radio) radio.checked = true;
      });
    };

    restore();
    update();
    form.addEventListener("change", (event) => {
      if (!(event.target instanceof HTMLInputElement) || event.target.type !== "radio") return;
      update();
      writeDraft();
    });
    form.addEventListener("submit", (event) => {
      // app.js may still open the confirm dialog and cancel this submit, so the
      // draft is dropped only when the dispatch finished un-cancelled.
      window.setTimeout(() => {
        if (event.defaultPrevented) return;
        try {
          window.sessionStorage.removeItem(key);
        } catch (error) {
          /* nothing to clear */
        }
      }, 0);
    });
  }

  document.querySelectorAll("[data-evaluation-form]").forEach(initForm);
})();
