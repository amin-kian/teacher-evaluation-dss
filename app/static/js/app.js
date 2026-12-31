document.addEventListener("DOMContentLoaded", () => {
  const drawer = document.getElementById("nav-drawer");
  const overlay = document.querySelector("[data-drawer-overlay]");
  const triggers = Array.from(document.querySelectorAll("[data-drawer-toggle]"));
  const closeButton = drawer?.querySelector("[data-drawer-close]");
  const focusableSelector = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const desktopQuery = window.matchMedia("(min-width: 1024px)");
  let lastTrigger = null;

  const drawerIsOpen = () => Boolean(drawer && drawer.classList.contains("is-open"));

  function drawerFocusables() {
    if (!drawer) return [];
    return Array.from(drawer.querySelectorAll(focusableSelector)).filter((element) => element.offsetParent !== null);
  }

  function openDrawer(trigger) {
    if (!drawer || drawerIsOpen()) return;
    lastTrigger = trigger || null;
    drawer.hidden = false;
    drawer.inert = false;
    if (overlay) overlay.hidden = false;
    document.body.classList.add("drawer-open");
    triggers.forEach((item) => item.setAttribute("aria-expanded", "true"));
    window.requestAnimationFrame(() => {
      // A second frame lets the browser paint the un-hidden drawer before it slides in.
      window.requestAnimationFrame(() => {
        drawer.classList.add("is-open");
        overlay?.classList.add("is-visible");
      });
    });
    const focusables = drawerFocusables();
    (focusables[0] || drawer).focus();
  }

  function closeDrawer({ restoreFocus = true } = {}) {
    if (!drawer || drawer.hidden) return;
    drawer.classList.remove("is-open");
    overlay?.classList.remove("is-visible");
    document.body.classList.remove("drawer-open");
    triggers.forEach((item) => item.setAttribute("aria-expanded", "false"));
    const finish = () => {
      drawer.hidden = true;
      drawer.inert = true;
      if (overlay) overlay.hidden = true;
    };
    if (reducedMotion.matches) finish();
    else window.setTimeout(finish, 180);
    if (restoreFocus && lastTrigger && typeof lastTrigger.focus === "function") lastTrigger.focus();
  }

  triggers.forEach((trigger) => {
    trigger.addEventListener("click", () => openDrawer(trigger));
  });
  closeButton?.addEventListener("click", () => closeDrawer());
  overlay?.addEventListener("click", () => closeDrawer());

  document.addEventListener("keydown", (event) => {
    if (!drawerIsOpen()) return;
    if (event.key === "Escape") {
      event.preventDefault();
      closeDrawer();
      return;
    }
    if (event.key !== "Tab") return;
    const focusables = drawerFocusables();
    if (!focusables.length) {
      event.preventDefault();
      drawer.focus();
      return;
    }
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    const active = document.activeElement;
    if (event.shiftKey && (active === first || active === drawer)) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && active === last) {
      event.preventDefault();
      first.focus();
    }
  });

  desktopQuery.addEventListener("change", (event) => {
    if (event.matches) closeDrawer({ restoreFocus: false });
  });

  // Collapsible sidebar groups; the collapsed state survives page loads.
  const groupStorageKey = "nav.collapsedGroups";
  const readCollapsedGroups = () => {
    try {
      const parsed = JSON.parse(window.localStorage.getItem(groupStorageKey) || "[]");
      return Array.isArray(parsed) ? parsed : [];
    } catch (error) {
      return [];
    }
  };
  const writeCollapsedGroups = (keys) => {
    try {
      window.localStorage.setItem(groupStorageKey, JSON.stringify(keys));
    } catch (error) {
      /* storage unavailable: collapse state simply is not remembered */
    }
  };

  document.querySelectorAll("[data-nav-group]").forEach((group) => {
    const toggle = group.querySelector("[data-nav-group-toggle]");
    const items = group.querySelector("[data-nav-group-items]");
    if (!toggle || !items) return;
    const key = group.dataset.navGroup;
    const setExpanded = (expanded) => {
      toggle.setAttribute("aria-expanded", String(expanded));
      items.hidden = !expanded;
    };
    const hasActive = group.dataset.navGroupHasActive === "true";
    setExpanded(hasActive || !readCollapsedGroups().includes(key));
    toggle.addEventListener("click", () => {
      const expanded = toggle.getAttribute("aria-expanded") === "true";
      setExpanded(!expanded);
      const keys = new Set(readCollapsedGroups());
      if (expanded) keys.add(key);
      else keys.delete(key);
      writeCollapsedGroups(Array.from(keys));
    });
  });

  document.querySelectorAll("[data-toggle-password]").forEach((toggle) => {
    toggle.addEventListener("click", () => {
      const input = document.getElementById(toggle.dataset.togglePassword);
      if (!input) return;
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      toggle.setAttribute("aria-label", show ? "پنهان کردن گذرواژه" : "نمایش گذرواژه");
      toggle.setAttribute("aria-pressed", String(show));
    });
  });

  document.querySelectorAll("[data-role-select]").forEach((select) => {
    const update = () => {
      const student = select.value === "STUDENT";
      document.querySelectorAll("[data-student-label]").forEach((element) => { element.hidden = !student; });
      document.querySelectorAll("[data-professor-label]").forEach((element) => { element.hidden = student; });
    };
    select.addEventListener("change", update);
    update();
  });

  // Evaluation form: choosing «همین الان» hides the Jalali start controls, so
  // they are disabled as well and their `required` rule cannot block the post.
  document.querySelectorAll("[data-start-mode-form]").forEach((form) => {
    const radios = Array.from(form.querySelectorAll('input[name="start_mode"]'));
    const windowFields = form.querySelector("[data-opens-window]");
    if (!radios.length || !windowFields) return;
    const update = () => {
      const now = radios.some((radio) => radio.checked && radio.value === "now");
      windowFields.hidden = now;
      windowFields.querySelectorAll("select, input").forEach((control) => { control.disabled = now; });
    };
    radios.forEach((radio) => radio.addEventListener("change", update));
    update();
  });

  // Bulk evaluation: tick which classes get an evaluation and show the count.
  document.querySelectorAll("[data-check-list]").forEach((group) => {
    const persianDigits = (value) => String(value).replace(/\d/g, (digit) => "۰۱۲۳۴۵۶۷۸۹"[digit]);
    const boxes = () => Array.from(group.querySelectorAll('input[type="checkbox"][name="class_ids"]'));
    const counter = group.querySelector("[data-selection-count]");
    const toggleAll = group.querySelector("[data-select-all-classes]");
    const allChecked = () => {
      const items = boxes();
      return items.length > 0 && items.every((box) => box.checked);
    };
    const update = () => {
      const items = boxes();
      const checked = items.filter((box) => box.checked).length;
      if (counter) counter.textContent = `${persianDigits(checked)} از ${persianDigits(items.length)} کلاس انتخاب شد`;
      if (toggleAll) toggleAll.textContent = allChecked() ? "برداشتن همه" : "انتخاب همه";
    };
    group.addEventListener("change", update);
    toggleAll?.addEventListener("click", () => {
      const target = !allChecked();
      boxes().forEach((box) => { box.checked = target; });
      update();
    });
    update();
  });

  const dialog = document.querySelector("[data-confirm-dialog]");
  let pendingForm = null;
  document.addEventListener("change", (event) => {
    const master = event.target.closest("[data-select-all]");
    if (!master) return;
    master.closest("[data-live-results]")?.querySelectorAll('input[name="user_ids"]').forEach((item) => { item.checked = master.checked; });
  });
  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    if (event.defaultPrevented) return;
    if (form.dataset.submitting === "true") {
      event.preventDefault();
      return;
    }
    if (dialog && form.dataset.confirmed !== "true") {
      let message = "";
      if (form.dataset.confirm) message = form.dataset.confirm;
      const status = form.querySelector('[name="status"]');
      if (form.dataset.confirmStatus && status && status.value !== form.dataset.confirmStatus) {
        message = form.dataset.confirmStatusMessage || "وضعیت حساب تغییر می‌کند؛ ادامه می‌دهید؟";
      }
      if (message) {
        event.preventDefault();
        pendingForm = form;
        dialog.querySelector("[data-confirm-message]").textContent = message;
        dialog.showModal();
        return;
      }
    }
    form.dataset.submitting = "true";
    window.setTimeout(() => {
      Array.from(form.elements).forEach((control) => {
        if (control.type === "submit") control.disabled = true;
      });
    }, 0);
  });
  dialog?.querySelector("[data-confirm-cancel]")?.addEventListener("click", () => {
    pendingForm = null;
    dialog.close();
  });
  dialog?.addEventListener("close", () => { pendingForm = null; });
  dialog?.querySelector("[data-confirm-ok]")?.addEventListener("click", () => {
    if (!pendingForm) return;
    pendingForm.dataset.confirmed = "true";
    dialog.close();
    pendingForm.requestSubmit();
  });

  // Row «⋯» menus: <details> opens on its own, but a floating menu also has to
  // close like one — on Escape, on a click elsewhere, and one at a time. The
  // listeners hang off the document so a live-refreshed list keeps working.
  const openRowMenus = () => Array.from(document.querySelectorAll("[data-row-menu][open]"));
  const closeRowMenus = (except) => {
    openRowMenus().forEach((menu) => {
      if (menu !== except) menu.open = false;
    });
  };
  // `toggle` does not bubble, so it is caught on the way down instead.
  document.addEventListener("toggle", (event) => {
    const menu = event.target;
    if (menu instanceof HTMLDetailsElement && menu.matches("[data-row-menu]") && menu.open) closeRowMenus(menu);
  }, true);
  document.addEventListener("click", (event) => {
    const target = event.target instanceof Element ? event.target : null;
    closeRowMenus(target?.closest("[data-row-menu]") || null);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    const open = openRowMenus();
    if (!open.length) return;
    closeRowMenus(null);
    open[0].querySelector("summary")?.focus();
  });

});