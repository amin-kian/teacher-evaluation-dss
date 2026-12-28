(() => {
  function initSearchSelect(root) {
    if (root.dataset.searchReady === "true") return;
    const input = root.querySelector("[data-search-select-input]");
    const hidden = root.querySelector("[data-search-select-value]");
    const results = root.querySelector("[data-search-select-results]");
    const selected = root.querySelector("[data-search-select-selected]");
    const selectedName = root.querySelector("[data-search-select-selected-name]");
    const selectedCode = root.querySelector("[data-search-select-selected-code]");
    const notice = root.querySelector("[data-search-select-notice]");
    const endpoint = root.dataset.endpoint;
    const field = root.dataset.field;
    if (!input || !hidden || !results || !endpoint) return;
    root.dataset.searchReady = "true";

    let controller = null;
    let timer = null;
    let options = [];
    let activeIndex = -1;

    function setNotice(message) {
      if (notice) notice.textContent = message || "";
    }

    function close() {
      results.hidden = true;
      input.setAttribute("aria-expanded", "false");
      input.removeAttribute("aria-activedescendant");
      activeIndex = -1;
    }

    function hideSelection() {
      if (selected) selected.hidden = true;
    }

    function syncSelection(item) {
      hidden.value = item.id;
      input.value = item.name;
      if (selectedName) selectedName.textContent = item.name;
      if (selectedCode) selectedCode.textContent = item.code;
      if (selected) selected.hidden = false;
      setNotice("");
      close();
    }

    function renderOptions(items) {
      options = items;
      results.replaceChildren();
      activeIndex = -1;
      if (!items.length) {
        const empty = document.createElement("li");
        empty.className = "search-select-empty";
        empty.setAttribute("role", "presentation");
        empty.textContent = "نتیجه‌ای پیدا نشد.";
        results.append(empty);
        results.hidden = false;
        input.setAttribute("aria-expanded", "true");
        return;
      }
      items.forEach((item, index) => {
        const option = document.createElement("li");
        option.id = `${field}-option-${index}`;
        option.className = "search-select-option";
        option.setAttribute("role", "option");
        option.setAttribute("aria-selected", "false");
        option.dataset.index = String(index);

        const name = document.createElement("span");
        name.className = "search-select-option-name";
        name.textContent = item.name;

        const code = document.createElement("span");
        code.className = "search-select-option-code ltr";
        code.dir = "ltr";
        code.textContent = item.code;

        option.append(name, code);
        option.addEventListener("mousedown", (event) => {
          event.preventDefault();
          syncSelection(item);
        });
        option.addEventListener("click", (event) => {
          event.preventDefault();
          syncSelection(item);
        });
        results.append(option);
      });
      results.hidden = false;
      input.setAttribute("aria-expanded", "true");
    }

    function updateActive(index) {
      const optionElements = Array.from(results.querySelectorAll('[role="option"]'));
      if (!optionElements.length) return;
      activeIndex = (index + optionElements.length) % optionElements.length;
      optionElements.forEach((option, optionIndex) => {
        const active = optionIndex === activeIndex;
        option.classList.toggle("is-active", active);
        option.setAttribute("aria-selected", String(active));
        if (active) {
          input.setAttribute("aria-activedescendant", option.id);
          option.scrollIntoView({ block: "nearest" });
        }
      });
    }

    async function fetchResults(query) {
      if (controller) controller.abort();
      const request = new AbortController();
      controller = request;
      const url = new URL(endpoint, window.location.origin);
      url.searchParams.set("q", query);
      try {
        const response = await fetch(url, {
          signal: request.signal,
          headers: { Accept: "application/json" },
        });
        if (!response.ok) throw new Error(String(response.status));
        const data = await response.json();
        if (request.signal.aborted) return;
        renderOptions(Array.isArray(data) ? data : []);
      } catch (error) {
        if (!request.signal.aborted) {
          setNotice("بارگیری نتیجه‌ها ناموفق بود.");
          renderOptions([]);
        }
      }
    }

    function scheduleFetch(value, delay) {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => fetchResults(value), delay);
    }

    input.addEventListener("focus", () => {
      scheduleFetch(input.value.trim(), 0);
    });
    input.addEventListener("input", () => {
      setNotice("");
      hidden.value = "";
      hideSelection();
      scheduleFetch(input.value.trim(), 200);
    });
    input.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        if (results.hidden) {
          fetchResults(input.value.trim());
          return;
        }
        updateActive(activeIndex + 1);
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        if (!results.hidden) updateActive(activeIndex - 1);
      } else if (event.key === "Enter") {
        if (!results.hidden && activeIndex >= 0 && options[activeIndex]) {
          event.preventDefault();
          syncSelection(options[activeIndex]);
        }
      } else if (event.key === "Escape") {
        close();
      }
    });
    input.addEventListener("blur", () => {
      window.setTimeout(() => {
        if (!root.contains(document.activeElement)) close();
      }, 120);
    });
    document.addEventListener("click", (event) => {
      if (!root.contains(event.target)) close();
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("[data-search-select]").forEach(initSearchSelect);
  });
})();