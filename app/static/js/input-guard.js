(() => {
  const allowed = {
    username: /^[A-Za-z0-9]$/,
    password: /^[A-Za-z0-9!@#$%^&*_\-.?]$/,
    academic: /^[A-Za-z0-9-]$/,
    classcode: /^[A-Za-z0-9]$/,
    digits: /^[0-9]$/,
    number: /^[0-9.\-]$/,
  };
  const messages = {
    digits: "فقط عدد انگلیسی وارد کنید. صفحه‌کلید را روی انگلیسی بگذارید.",
    number: "فقط عدد انگلیسی، نقطه اعشار و علامت منفی وارد کنید. صفحه‌کلید را روی انگلیسی بگذارید.",
    username: "فقط حروف و اعداد انگلیسی وارد کنید. صفحه‌کلید را روی انگلیسی بگذارید.",
    academic: "فقط حروف انگلیسی، اعداد انگلیسی و خط تیره وارد کنید. صفحه‌کلید را روی انگلیسی بگذارید.",
    classcode: "فقط حروف و اعداد انگلیسی وارد کنید. صفحه‌کلید را روی انگلیسی بگذارید.",
    password: "فقط حروف، اعداد انگلیسی و نشانه‌های مجاز وارد کنید. صفحه‌کلید را روی انگلیسی بگذارید.",
  };

  function filter(value, type) {
    return Array.from(value).filter((character) => allowed[type].test(character)).join("");
  }

  function notify(input, invalid) {
    const notice = document.getElementById(`${input.id}-notice`);
    if (!notice) return;
    window.clearTimeout(input.noticeTimer);
    notice.textContent = invalid ? messages[input.dataset.allow] : "";
    if (invalid) {
      input.noticeTimer = window.setTimeout(() => {
        notice.textContent = "";
      }, 5000);
    }
  }

  document.querySelectorAll("[data-allow]").forEach((input) => {
    const type = input.dataset.allow;
    if (!allowed[type]) return;
    input.addEventListener("beforeinput", (event) => {
      if (event.cancelable && !event.isComposing && event.data && filter(event.data, type) !== event.data) {
        event.preventDefault();
        notify(input, true);
      }
    });
    input.addEventListener("keydown", (event) => {
      if (!event.isComposing && !event.ctrlKey && !event.metaKey && !event.altKey &&
          event.key.length === 1 && filter(event.key, type) !== event.key) {
        event.preventDefault();
        notify(input, true);
      }
    });
    ["paste", "drop"].forEach((eventName) => input.addEventListener(eventName, (event) => {
      const transfer = event.clipboardData || event.dataTransfer;
      const raw = transfer?.getData("text") || "";
      let accepted = filter(raw, type);
      if (accepted === raw) return;
      event.preventDefault();
      const start = input.selectionStart ?? input.value.length;
      const end = input.selectionEnd ?? input.value.length;
      if (input.maxLength >= 0) {
        accepted = accepted.slice(0, Math.max(0, input.maxLength - (input.value.length - (end - start))));
      }
      if (accepted) {
        input.setRangeText(accepted, start, end, "end");
        input.dispatchEvent(new Event("input", { bubbles: true }));
      }
      notify(input, true);
    }));
    input.addEventListener("input", (event) => {
      if (event.isComposing) return;
      const filtered = filter(input.value, type);
      const changed = filtered !== input.value;
      if (changed) input.value = filtered;
      notify(input, changed);
    });
    input.addEventListener("compositionend", () => {
      const filtered = filter(input.value, type);
      const changed = filtered !== input.value;
      if (changed) input.value = filtered;
      notify(input, changed);
    });
  });
})();