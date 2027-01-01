(() => {
  function initLiveList(root) {
    if (root.dataset.liveReady === "true") return;
    const form = root.querySelector("[data-live-form]");
    const results = root.querySelector("[data-live-results]");
    const search = form?.querySelector("[data-live-search]");
    const clear = form?.querySelector("[data-live-clear]");
    const progress = root.querySelector("[data-live-progress]");
    const announcer = root.querySelector("[data-live-announcer]");
    if (!form || !results) return;
    root.dataset.liveReady = "true";

    let timer = null;
    let controller = null;
    const formState = () => {
      const params = new URLSearchParams();
      new FormData(form).forEach((value, key) => {
        const text = String(value).trim();
        if (text && key !== "page" && key !== "partial") params.append(key, text);
      });
      return params.toString();
    };
    let currentState = formState();
    let renderedState = currentState;
    let renderedPage = results.querySelector("[data-live-fragment]")?.dataset.page || "1";

    function setLoading(loading) {
      results.classList.toggle("is-loading", loading);
      results.setAttribute("aria-busy", String(loading));
      progress?.classList.toggle("is-active", loading);
    }

    function cancelPending() {
      window.clearTimeout(timer);
      controller?.abort();
      controller = null;
    }

    async function loadResults(state, page = "1") {
      if (state === renderedState && page === renderedPage) {
        setLoading(false);
        return;
      }
      const params = new URLSearchParams(state);
      if (page !== "1") params.set("page", page);
      params.set("partial", "1");
      const url = new URL(form.action);
      url.search = params.toString();
      const request = new AbortController();
      controller = request;
      setLoading(true);
      try {
        const response = await fetch(url, { signal: request.signal });
        if (!response.ok) throw new Error(`List request failed (${response.status})`);
        const html = await response.text();
        if (request.signal.aborted) return;
        const fragment = new DOMParser().parseFromString(html, "text/html").querySelector("[data-live-fragment]");
        if (!fragment) throw new Error("Missing list fragment");
        results.replaceChildren(fragment);
        renderedState = state;
        renderedPage = fragment.dataset.page || page;
        params.delete("partial");
        if (renderedPage === "1") params.delete("page");
        else params.set("page", renderedPage);
        url.search = params.toString();
        window.history.replaceState(window.history.state, "", url);
        const count = fragment.querySelector("[data-result-count]")?.textContent?.trim();
        if (announcer) announcer.textContent = count || "نتیجه‌ای پیدا نشد.";
      } catch (error) {
        if (!request.signal.aborted && announcer) {
          announcer.textContent = "بارگیری نتیجه‌ها ناموفق بود. دوباره تلاش کنید.";
        }
      } finally {
        if (controller === request) {
          controller = null;
          setLoading(false);
        }
      }
    }

    function applyFilters({ debounce = false, force = false } = {}) {
      const state = formState();
      if (state === currentState && !force) return;
      currentState = state;
      // Interrupt the previous fetch on input, not when the debounce expires.
      cancelPending();
      if (clear) clear.hidden = !state;
      if (debounce && state !== renderedState) {
        setLoading(true);
        timer = window.setTimeout(() => loadResults(state), 250);
      } else {
        loadResults(state);
      }
    }

    form.addEventListener("submit", (event) => {
      event.preventDefault();
      applyFilters({ force: true });
    });
    search?.addEventListener("input", () => applyFilters({ debounce: true }));
    form.querySelectorAll("select, input[type=checkbox], input[type=radio]").forEach((control) => {
      control.addEventListener("change", () => applyFilters());
    });
    const modifiedClick = (event) => event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey;
    clear?.addEventListener("click", (event) => {
      if (modifiedClick(event)) return;
      event.preventDefault();
      form.reset();
      if (search) search.value = "";
      form.querySelectorAll("select").forEach((select) => { select.selectedIndex = 0; });
      applyFilters({ force: true });
    });
    results.addEventListener("click", (event) => {
      const link = event.target.closest(".pagination a");
      if (!link || modifiedClick(event) || link.origin !== window.location.origin) return;
      event.preventDefault();
      const state = formState();
      if (state !== renderedState) {
        applyFilters({ force: true });
        return;
      }
      cancelPending();
      loadResults(state, new URL(link.href).searchParams.get("page") || "1");
    });
  }

  document.querySelectorAll("[data-live-list]").forEach(initLiveList);
})();