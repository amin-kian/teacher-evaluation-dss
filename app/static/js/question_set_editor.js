/* Question-set workspace: every question action posts through fetch and patches
   the cards in place, so the administrator never loses the page while editing a
   draft set. Each card saves itself; the same forms still work as plain browser
   posts (flash message + redirect to the card anchor) when this file does not run. */
(() => {
  "use strict";

  const root = document.querySelector("[data-question-workspace]");
  if (!root) return;
  const editable = root.dataset.editable === "true";
  const list = root.querySelector("[data-question-list]");
  if (!editable || !list) return;

  const FALLBACK_ERROR = "خطایی رخ داد؛ صفحه را دوباره بارگذاری کنید.";
  const persianDigits = (value) => String(value).replace(/\d/g, (digit) => "۰۱۲۳۴۵۶۷۸۹"[digit]);

  const cards = () => Array.from(list.querySelectorAll("[data-question-item]"));
  const cardOf = (node) => (node instanceof Element ? node.closest("[data-question-item]") : null);
  const textareaOf = (card) => (card ? card.querySelector("[data-question-text]") : null);
  const isDirty = (card) => {
    const textarea = textareaOf(card);
    return Boolean(textarea) && textarea.value !== (card.dataset.savedText || "");
  };
  const dirtyCards = () => cards().filter(isDirty);

  function setCardState(card, message, kind = "") {
    const node = card?.querySelector("[data-question-state]");
    if (!node) return;
    node.textContent = message || "";
    if (kind) node.dataset.state = kind;
    else delete node.dataset.state;
  }

  function showCardError(card, message) {
    const node = card?.querySelector("[data-question-error]");
    const textarea = textareaOf(card);
    if (!node) return;
    node.textContent = message || "";
    node.hidden = !message;
    if (!textarea) return;
    if (message) textarea.setAttribute("aria-invalid", "true");
    else textarea.removeAttribute("aria-invalid");
  }

  function renumber() {
    const items = cards();
    items.forEach((card, index) => {
      const number = card.querySelector("[data-question-number]");
      if (number) number.textContent = `سؤال ${persianDigits(index + 1)}`;
      const up = card.querySelector('[data-move="up"]');
      const down = card.querySelector('[data-move="down"]');
      if (up) up.disabled = index === 0;
      if (down) down.disabled = index === items.length - 1;
    });
    const total = root.querySelector("[data-question-total]");
    if (total) total.textContent = persianDigits(items.length);
  }

  function syncCard(card) {
    const save = card.querySelector("[data-save-card]");
    const dirty = isDirty(card);
    if (save) save.disabled = !dirty;
    if (!dirty) setCardState(card);
  }

  function setCardBusy(card, busy) {
    if (!card) return;
    card.classList.toggle("is-busy", busy);
    card.setAttribute("aria-busy", String(busy));
    card.querySelectorAll("button").forEach((button) => {
      button.disabled = busy;
    });
    if (!busy) {
      renumber();
      syncCard(card);
    }
  }

  async function postForm(form) {
    let response;
    try {
      response = await fetch(form.action, {
        method: "POST",
        body: new FormData(form),
        headers: { Accept: "application/json", "X-Requested-With": "XMLHttpRequest" },
        credentials: "same-origin",
      });
    } catch (error) {
      return { ok: false, errors: {}, message: "ارتباط با سرور برقرار نشد؛ دوباره تلاش کنید." };
    }
    let payload = null;
    try {
      payload = await response.json();
    } catch (error) {
      payload = null;
    }
    if (response.ok && payload && payload.ok === true) return { ok: true, payload };
    const errors = (payload && payload.errors) || {};
    const message = Object.values(errors)[0] || FALLBACK_ERROR;
    return { ok: false, errors, message };
  }

  async function saveCard(card) {
    if (!card || !isDirty(card)) return true;
    const form = card.querySelector('[data-editor-form="update"]');
    const textarea = textareaOf(card);
    if (!textarea.value.trim()) {
      showCardError(card, "متن سؤال نمی‌تواند خالی باشد.");
      setCardState(card, "ذخیره نشد", "error");
      textarea.focus();
      return false;
    }
    showCardError(card, "");
    setCardBusy(card, true);
    setCardState(card, "در حال ذخیره…", "pending");
    const result = await postForm(form);
    setCardBusy(card, false);
    if (!result.ok) {
      showCardError(card, result.errors.text || result.message);
      setCardState(card, "ذخیره نشد", "error");
      return false;
    }
    const question = result.payload.question;
    card.dataset.savedText = question.text;
    textarea.value = question.text;
    setCardState(card, "ذخیره شد", "saved");
    window.setTimeout(() => {
      if (card.querySelector("[data-question-state]")?.dataset.state === "saved") setCardState(card);
    }, 2500);
    syncCard(card);
    return true;
  }

  async function toggleCard(card, form, button) {
    setCardBusy(card, true);
    showCardError(card, "");
    const result = await postForm(form);
    setCardBusy(card, false);
    if (!result.ok) {
      showCardError(card, result.message);
      setCardState(card, "وضعیت تغییر نکرد", "error");
      return;
    }
    const active = result.payload.question.is_active;
    const status = card.querySelector("[data-question-status]");
    if (status) {
      status.innerHTML = `<span class="badge badge-${active ? "active" : "inactive"}">${active ? "فعال" : "غیرفعال"}</span>`;
    }
    if (button) {
      button.textContent = active ? "غیرفعال‌کردن" : "فعال‌کردن";
      button.classList.toggle("button-danger", active);
      button.classList.toggle("button-secondary", !active);
    }
    setCardState(card, active ? "سؤال فعال شد" : "سؤال غیرفعال شد", "saved");
  }

  function orderCards(order, focusTarget) {
    const byId = new Map(cards().map((card) => [card.dataset.questionId, card]));
    order.forEach((id) => {
      const card = byId.get(String(id));
      if (card) list.appendChild(card);
    });
    renumber();
    if (focusTarget && typeof focusTarget.focus === "function") focusTarget.focus();
  }

  async function moveCard(card, form, button) {
    setCardBusy(card, true);
    const result = await postForm(form);
    setCardBusy(card, false);
    if (!result.ok) {
      showCardError(card, result.message);
      setCardState(card, "جابه‌جایی انجام نشد", "error");
      return;
    }
    orderCards(result.payload.order, button);
  }

  function showEmptyState() {
    const template = root.querySelector("[data-empty-template]");
    if (template) list.appendChild(template.content.cloneNode(true));
  }

  async function deleteCard(card, form) {
    setCardBusy(card, true);
    const result = await postForm(form);
    if (!result.ok) {
      setCardBusy(card, false);
      showCardError(card, result.message);
      setCardState(card, "حذف انجام نشد", "error");
      return;
    }
    const neighbour = card.nextElementSibling || card.previousElementSibling;
    card.remove();
    if (!cards().length) showEmptyState();
    renumber();
    if (neighbour) neighbour.focus({ preventScroll: true });
    else root.querySelector("[data-add-text]")?.focus();
  }

  async function addQuestion(form) {
    const textarea = form.querySelector("[data-add-text]");
    const errorNode = form.querySelector("[data-add-error]");
    const submit = form.querySelector("[data-add-submit]");
    const showError = (message) => {
      if (!errorNode) return;
      errorNode.textContent = message || "";
      errorNode.hidden = !message;
    };
    if (!textarea.value.trim()) {
      showError("متن سؤال نمی‌تواند خالی باشد.");
      textarea.focus();
      return;
    }
    showError("");
    if (submit) submit.disabled = true;
    form.setAttribute("aria-busy", "true");
    const result = await postForm(form);
    if (submit) submit.disabled = false;
    form.removeAttribute("aria-busy");
    if (!result.ok) {
      showError(result.errors.text || result.message);
      textarea.focus();
      return;
    }
    list.querySelector(".empty-state")?.remove();
    list.insertAdjacentHTML("beforeend", result.payload.html);
    const card = list.lastElementChild;
    if (card) {
      card.dataset.savedText = result.payload.question.text;
      bindCard(card);
    }
    textarea.value = "";
    textarea.focus();
    renumber();
  }

  root.addEventListener("submit", (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    const kind = form.dataset.editorForm;
    if (!kind) {
      // Publish, archive and delete reload the page; beforeunload warns when a
      // card still holds unsaved text.
      return;
    }
    // Actions with data-confirm are confirmed by the shared dialog in app.js,
    // which re-submits the form with data-confirmed="true".
    if (form.dataset.confirm && form.dataset.confirmed !== "true") return;
    event.preventDefault();
    const card = cardOf(form);
    if (kind === "add") {
      addQuestion(form);
    } else if (kind === "update") {
      saveCard(card);
    } else if (kind === "toggle") {
      toggleCard(card, form, form.querySelector("[data-toggle-card]"));
    } else if (kind === "move") {
      moveCard(card, form, form.querySelector(`[data-move="${form.dataset.direction}"]`));
    } else if (kind === "delete") {
      deleteCard(card, form);
    }
  });

  window.addEventListener("beforeunload", (event) => {
    if (!dirtyCards().length) return;
    event.preventDefault();
    event.returnValue = "";
  });

  function bindCard(card) {
    const textarea = textareaOf(card);
    if (!textarea || textarea.dataset.bound === "true") return;
    textarea.dataset.bound = "true";
    card.dataset.savedText = textarea.value;
    textarea.addEventListener("input", () => {
      const dirty = isDirty(card);
      if (dirty) showCardError(card, "");
      setCardState(card, dirty ? "ذخیره‌نشده" : "", dirty ? "pending" : "");
      syncCard(card);
    });
    syncCard(card);
  }

  cards().forEach(bindCard);
  renumber();
})();
