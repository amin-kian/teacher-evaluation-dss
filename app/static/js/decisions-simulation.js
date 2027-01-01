(() => {
  function make(tag, attributes = {}, text = "") {
    const node = document.createElement(tag);
    Object.entries(attributes).forEach(([key, value]) => node.setAttribute(key, value));
    if (text) node.textContent = text;
    return node;
  }

  function initRuleForm(form) {
    const panel = document.querySelector("[data-simulation]");
    const scopeSelect = form.querySelector("[data-rule-scope]");
    const metricSelect = form.querySelector("[data-rule-metric]");
    const operatorSelect = form.querySelector("[data-rule-operator]");
    const thresholdMin = form.querySelector("#threshold_min");
    const thresholdMaxField = form.querySelector("[data-threshold-max]");
    const thresholdMax = form.querySelector("#threshold_max");
    const unitLabel = form.querySelector("[data-unit-label]");
    const rangeHint = form.querySelector("[data-range-hint]");
    const charInput = form.querySelector("[data-char-input]");
    const charCount = form.querySelector("[data-char-count]");
    let metrics = {};
    try {
      metrics = JSON.parse(form.dataset.metrics || "{}");
    } catch (error) {
      metrics = {};
    }
    const defsFor = (scope) => metrics[scope] || [];
    const findMetric = (scope, value) => defsFor(scope).find((item) => item.value === value);

    function updateMetricHints() {
      const definition = findMetric(scopeSelect.value, metricSelect.value);
      if (!definition) return;
      if (unitLabel) unitLabel.textContent = definition.unit;
      if (rangeHint) rangeHint.textContent = definition.range;
    }

    function populateMetrics() {
      const previous = metricSelect.value;
      const defs = defsFor(scopeSelect.value);
      metricSelect.replaceChildren();
      defs.forEach((definition) => {
        const option = make("option", { value: definition.value }, definition.label);
        metricSelect.append(option);
      });
      if (defs.some((definition) => definition.value === previous)) {
        metricSelect.value = previous;
      } else if (defs.length) {
        metricSelect.value = defs[0].value;
      }
      updateMetricHints();
    }

    function updateOperator() {
      if (!thresholdMaxField || !thresholdMax) return;
      const between = operatorSelect.value === "BETWEEN";
      thresholdMaxField.hidden = !between;
      thresholdMax.disabled = !between;
    }

    function updateCounter() {
      if (!charInput || !charCount) return;
      charCount.textContent = `${charInput.value.length} / 500`;
    }

    scopeSelect?.addEventListener("change", () => {
      populateMetrics();
      scheduleSimulation();
    });
    metricSelect?.addEventListener("change", () => {
      updateMetricHints();
      scheduleSimulation();
    });
    operatorSelect?.addEventListener("change", () => {
      updateOperator();
      scheduleSimulation();
    });
    charInput?.addEventListener("input", updateCounter);
    updateOperator();
    updateCounter();
    updateMetricHints();

    if (!panel) return;
    const resultBox = panel.querySelector("[data-simulation-result]");
    const semesterSelect = panel.querySelector("[data-simulation-semester]");
    const endpoint = panel.dataset.simulateUrl;
    let timer = null;
    let controller = null;

    function render(data) {
      if (!resultBox) return;
      resultBox.replaceChildren();
      if (!data.ok) {
        resultBox.append(make("p", { class: "muted", "data-simulation-empty": "" }, data.error || "پیش‌نمایش ممکن نشد."));
        return;
      }
      const summary = make("p", { "data-simulation-summary": "" });
      summary.append(document.createTextNode("با این قانون در نیم‌سال "));
      summary.append(make("span", { dir: "auto" }, data.semester_title || ""));
      summary.append(document.createTextNode(" مطابقت دارند: "));
      summary.append(make("bdi", { class: "ltr", dir: "ltr", "data-simulation-count": "" }, String(data.count)));
      summary.append(document.createTextNode(" مورد"));
      resultBox.append(summary);
      if (!data.subject_count) {
        resultBox.append(make("p", { class: "muted", "data-simulation-empty": "" }, "در این نیم‌سال دادهٔ واجد شرایطی برای بررسی این قانون وجود ندارد."));
        return;
      }
      if (data.matches && data.matches.length) {
        const list = make("ul", { class: "simulation-matches" });
        data.matches.forEach((match) => {
          const item = make("li");
          item.append(make("span", { dir: "auto" }, match.name));
          item.append(document.createTextNode(" — "));
          item.append(make("bdi", { class: "ltr", dir: "ltr" }, match.value_text));
          list.append(item);
        });
        resultBox.append(list);
        if (data.count > data.matches.length) {
          resultBox.append(make("p", { class: "muted" }, `و ${data.count - data.matches.length} مورد دیگر`));
        }
      } else {
        resultBox.append(make("p", { class: "muted", "data-simulation-empty": "" }, "هیچ موردی با این قانون مطابقت ندارد."));
      }
    }

    async function runSimulation() {
      controller?.abort();
      controller = new AbortController();
      const params = new URLSearchParams();
      params.set("scope", scopeSelect.value);
      params.set("metric", metricSelect.value);
      params.set("operator", operatorSelect.value);
      params.set("threshold_min", thresholdMin ? thresholdMin.value.trim() : "");
      params.set("threshold_max", operatorSelect.value === "BETWEEN" && thresholdMax ? thresholdMax.value.trim() : "");
      if (semesterSelect && semesterSelect.value) params.set("semester", semesterSelect.value);
      const url = `${endpoint}?${params.toString()}`;
      try {
        const response = await fetch(url, { signal: controller.signal });
        if (!response.ok) throw new Error(`Simulation failed (${response.status})`);
        const data = await response.json();
        if (!controller.signal.aborted) render(data);
      } catch (error) {
        if (!controller.signal.aborted && resultBox) {
          resultBox.replaceChildren(make("p", { class: "muted", "data-simulation-empty": "" }, "پیش‌نمایش ممکن نشد؛ دوباره تلاش کنید."));
        }
      }
    }

    function scheduleSimulation() {
      window.clearTimeout(timer);
      timer = window.setTimeout(runSimulation, 300);
    }

    [scopeSelect, metricSelect, operatorSelect, thresholdMin, thresholdMax].forEach((control) => {
      control?.addEventListener("input", scheduleSimulation);
      control?.addEventListener("change", scheduleSimulation);
    });
    semesterSelect?.addEventListener("change", scheduleSimulation);
  }

  document.querySelectorAll("[data-rule-form]").forEach(initRuleForm);
})();
