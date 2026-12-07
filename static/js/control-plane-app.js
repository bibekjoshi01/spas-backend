(function () {
  const DEFAULT_LOGIN_URL = "/api/control-plane-mod/login";
  let modalEpoch = 0;
  let modalReturnFocus = null;
  let modalScroll = "";
  let modalInert = [];

  function storageGet(storage, key) {
    try { return window[storage].getItem(key); } catch { return null; }
  }

  function storageSet(storage, key, value) {
    try { window[storage].setItem(key, value); } catch { /* Storage may be disabled. */ }
  }

  function byId(id) {
    return document.getElementById(id);
  }

  function escapeHtml(value) {
    return String(value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function showToast(message, type) {
    const toastContainer = byId("toast-container");
    if (!toastContainer || !message) {
      return;
    }

    const toast = document.createElement("div");
    const isError = type === "error";

    toast.className =
      "pointer-events-auto flex items-start gap-3 rounded-3xl border px-4 py-3 shadow-soft transition duration-200 " +
      (isError ? "border-rose-200 bg-rose-50 text-rose-800" : "border-emerald-200 bg-emerald-50 text-emerald-800");
    toast.innerHTML =
      '<div class="mt-0.5 h-2.5 w-2.5 rounded-full ' +
      (isError ? "bg-rose-500" : "bg-emerald-500") +
      '"></div><div class="min-w-0 flex-1"><p class="text-sm font-semibold">' +
      (isError ? "Action failed" : "Success") +
      '</p><p class="mt-1 text-sm leading-6">' +
      escapeHtml(message) +
      "</p></div>";

    toastContainer.appendChild(toast);

    window.setTimeout(function () {
      toast.classList.add("opacity-0", "translate-y-2");
      window.setTimeout(function () {
        toast.remove();
      }, 220);
    }, 3200);
  }

  function showModalBanner(form, message) {
    const banner = form.querySelector("[data-form-error]");
    if (!banner) {
      showToast(message, "error");
      return;
    }

    banner.textContent = message;
    banner.classList.remove("hidden");
  }

  function hideModalBanner(form) {
    const banner = form.querySelector("[data-form-error]");
    if (!banner) {
      return;
    }

    banner.textContent = "";
    banner.classList.add("hidden");
    form.querySelectorAll("[data-field-error]").forEach(function (node) { node.remove(); });
    form.querySelectorAll('[aria-invalid="true"]').forEach(function (element) {
      element.removeAttribute("aria-invalid");
      const descriptions = (element.getAttribute("aria-describedby") || "").split(/\s+/).filter(function (id) { return id && !id.startsWith("error-"); });
      if (descriptions.length) { element.setAttribute("aria-describedby", descriptions.join(" ")); }
      else { element.removeAttribute("aria-describedby"); }
    });
  }

  function showFieldErrors(form, data) {
    if (!data || typeof data !== "object") { return null; }
    let first = null;
    Object.entries(data).forEach(function ([field, messages]) {
      const name = field.replace(/[A-Z]/g, function (letter) { return "_" + letter.toLowerCase(); });
      const control = form.elements.namedItem(name);
      if (!control || !control.setAttribute) { return; }
      const error = document.createElement("p");
      error.id = "error-" + name;
      error.dataset.fieldError = "true";
      error.className = "mt-2 text-sm text-rose-300";
      error.textContent = Array.isArray(messages) ? messages.join(" ") : String(messages);
      control.setAttribute("aria-invalid", "true");
      control.setAttribute("aria-describedby", [control.getAttribute("aria-describedby"), error.id].filter(Boolean).join(" "));
      control.after(error);
      first = first || control;
    });
    return first;
  }

  function extractFormPayload(form) {
    const payload = {};

    Array.from(form.elements).forEach(function (element) {
      if (!element.name || element.disabled) {
        return;
      }

      if (element.name === "csrfmiddlewaretoken" || element.name === "form_context") {
        return;
      }

      if (element.type === "checkbox") {
        payload[element.name] = element.checked;
        return;
      }

      if (element.type === "radio") {
        if (element.checked) {
          payload[element.name] = element.value;
        }
        return;
      }

      if (element.type === "file") {
        return;
      }

      payload[element.name] = element.value;
    });

    if (payload.password === "") {
      delete payload.password;
    }

    return payload;
  }

  async function requestJson(url, options) {
    const response = await fetch(url, {
      credentials: "same-origin",
      ...options,
      headers: {
        "X-CSRFToken": document.querySelector('meta[name="csrf-token"]')?.content || "",
        ...(options && options.headers ? options.headers : {}),
      },
    });

    const contentType = response.headers.get("content-type") || "";
    let data = null;
    if (contentType.includes("application/json")) {
      data = await response.json();
    } else {
      data = await response.text();
    }

    if (!response.ok) {
      const error = new Error("Request failed");
      error.data = data;
      error.response = response;
      throw error;
    }

    return { response, data };
  }

  function stringifyError(data, response) {
    if (response && (response.status === 401 || response.status === 403)) {
      return "Your session may have expired or you do not have permission. Sign in again and retry.";
    }
    if (response && response.status >= 500 && (!data || typeof data === "string")) {
      return "The server could not confirm this action. Check the client or user directory before retrying. If it is missing, ask your administrator to check the server logs.";
    }
    if (!data) {
      return "The connection ended before this action was confirmed. Check the client or user directory before retrying.";
    }

    if (typeof data === "string") {
      return "The server returned an unexpected response. Please refresh and check the directory before retrying.";
    }

    if (data.detail) {
      return data.detail;
    }

    if (data.error) {
      return data.error;
    }

    if (Array.isArray(data)) {
      return data.join(" ");
    }

    if (typeof data === "object") {
      const messages = [];
      Object.entries(data).forEach(function ([field, value]) {
        if (field === "success") {
          return;
        }
        const normalized = Array.isArray(value) ? value.join(" ") : String(value);
        messages.push(field === "non_field_errors" ? normalized : `${field}: ${normalized}`);
      });
      return messages.join(" ");
    }

    return "We could not complete that request.";
  }

  function openModal(url) {
    if (document.querySelector('form[data-submitting="true"]')) {
      return;
    }
    const modal = byId("modal-body");
    if (!modal || !url) {
      return;
    }
    const epoch = ++modalEpoch;
    modalReturnFocus = document.activeElement?.closest("details")?.querySelector("summary") || document.activeElement;
    document.querySelectorAll("details[data-action-menu]").forEach(function (menu) { menu.open = false; });
    modalScroll = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    modalInert = Array.from(document.querySelectorAll("#sidebar, header, main")).map(function (element) {
      const previous = element.inert;
      element.inert = true;
      return [element, previous];
    });

    modal.innerHTML =
      '<div role="dialog" aria-modal="true" aria-label="Loading form" tabindex="-1" class="fixed inset-0 z-50 flex items-center justify-center p-4"><div role="status" class="rounded-3xl border border-white/10 bg-slate-950 px-5 py-4 text-white shadow-soft"><span class="cp-spinner" aria-hidden="true"></span> Loading form…</div></div>';
    modal.firstElementChild.focus();

    fetch(url, {
      credentials: "same-origin",
      headers: {
        "X-Requested-With": "XMLHttpRequest",
      },
    })
      .then(function (response) {
        if (response.redirected || response.url.includes("/accounts/login/")) {
          window.location.href = "/accounts/login/?next=" + encodeURIComponent(window.location.pathname + window.location.search);
          return null;
        }
        if (!response.ok) {
          throw new Error("Could not open modal");
        }
        return response.text();
      })
      .then(function (html) {
        if (html === null || epoch !== modalEpoch) {
          return;
        }
        modal.innerHTML = html;
        const first = modal.querySelector('input:not([type="hidden"]), select, button') || modal.querySelector('[role="dialog"]');
        if (first) { first.focus(); }
      })
      .catch(function () {
        if (epoch !== modalEpoch) { return; }
        closeModal();
        showToast("The form could not be opened. Please try again.", "error");
      });
  }

  function closeModal() {
    if (document.querySelector('form[data-submitting="true"]')) {
      return;
    }
    const modal = byId("modal-body");
    if (modal) {
      ++modalEpoch;
      modal.innerHTML = "";
      document.body.style.overflow = modalScroll;
      modalInert.forEach(function ([element, previous]) { element.inert = previous; });
      modalInert = [];
      if (modalReturnFocus?.isConnected) { modalReturnFocus.focus(); }
    }
  }

  async function submitApiForm(form) {
    if (form.dataset.submitting === "true") {
      return;
    }
    const apiUrl = form.dataset.apiUrl || form.getAttribute("action");
    const apiMethod = (form.dataset.apiMethod || form.getAttribute("method") || "post").toUpperCase();
    const successMessage = form.dataset.successMessage || "Saved successfully.";
    const payload = extractFormPayload(form);
    const submitButton = form.querySelector('[type="submit"]');
    const buttonHtml = submitButton ? submitButton.innerHTML : "";
    const controls = Array.from(form.elements).map(function (element) {
      return [element, element.disabled];
    });
    const progress = document.createElement("div");
    progress.setAttribute("role", "status");
    progress.setAttribute("aria-live", "polite");
    progress.className = "flex items-center gap-3 rounded-2xl border border-sky-400/20 bg-sky-400/10 px-4 py-3 text-sm text-sky-200";
    progress.innerHTML = '<span class="cp-spinner" aria-hidden="true"></span><span><span data-progress-message></span> <span data-progress-elapsed aria-hidden="true"></span></span>';
    const progressText = progress.querySelector("[data-progress-message]");
    const elapsedText = progress.querySelector("[data-progress-elapsed]");
    const processingMessage = form.dataset.processingMessage || "Saving your changes. Please wait…";
    progressText.textContent = processingMessage;

    hideModalBanner(form);
    form.dataset.submitting = "true";
    form.setAttribute("aria-busy", "true");
    controls.forEach(function ([element]) { element.disabled = true; });
    form.prepend(progress);
    if (submitButton) {
      submitButton.innerHTML = '<span class="cp-spinner" aria-hidden="true"></span> ' +
        escapeHtml(form.dataset.processingLabel || "Saving…");
    }
    const startedAt = Date.now();
    let errorField = null;
    const progressTimer = window.setInterval(function () {
      const elapsed = Math.floor((Date.now() - startedAt) / 1000);
      elapsedText.textContent = "(" + elapsed + "s)";
    }, 1000);

    try {
      await requestJson(apiUrl, {
        method: apiMethod,
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify(payload),
      });

      showToast(successMessage, "success");
      storageSet("sessionStorage", "control-plane-success", successMessage);
      form.dataset.submitting = "false";
      closeModal();
      window.setTimeout(function () {
        window.location.reload();
      }, 600);
    } catch (error) {
      const message = stringifyError(error.data, error.response);
      showModalBanner(form, message);
      errorField = showFieldErrors(form, error.data);
      showToast(message, "error");
    } finally {
      window.clearInterval(progressTimer);
      progress.remove();
      form.dataset.submitting = "false";
      form.removeAttribute("aria-busy");
      controls.forEach(function ([element, disabled]) { element.disabled = disabled; });
      if (submitButton) { submitButton.innerHTML = buttonHtml; }
      if (errorField) { errorField.focus(); }
    }
  }

  function bindSidebar() {
    const body = document.body;
    const sidebar = byId("sidebar");
    const overlay = byId("sidebar-overlay");
    const toggleButtons = document.querySelectorAll("[data-sidebar-toggle]");

    function openSidebar() {
      body.classList.add("sidebar-open");
      toggleButtons.forEach(function (button) { button.setAttribute("aria-expanded", "true"); });
      if (overlay) {
        overlay.classList.remove("hidden");
      }
      if (sidebar) {
        sidebar.inert = false;
        sidebar.classList.remove("-translate-x-full");
        sidebar.querySelector("[data-sidebar-close]")?.focus();
      }
      document.querySelectorAll("header, main").forEach(function (element) { element.inert = true; });
    }

    function closeSidebar() {
      const wasOpen = body.classList.contains("sidebar-open");
      body.classList.remove("sidebar-open");
      toggleButtons.forEach(function (button) { button.setAttribute("aria-expanded", "false"); });
      if (overlay) {
        overlay.classList.add("hidden");
      }
      if (sidebar) {
        sidebar.inert = window.innerWidth < 1280;
        sidebar.classList.add("-translate-x-full");
      }
      if (!byId("modal-body")?.querySelector('[role="dialog"]')) {
        document.querySelectorAll("header, main").forEach(function (element) { element.inert = false; });
      }
      if (wasOpen && window.innerWidth < 1280) { toggleButtons[0]?.focus(); }
    }

    function toggleSidebar() {
      const isMobile = window.matchMedia("(max-width: 1279px)").matches;
      if (isMobile) {
        if (body.classList.contains("sidebar-open")) {
          closeSidebar();
        } else {
          openSidebar();
        }
        return;
      }

      body.classList.toggle("sidebar-collapsed");
      toggleButtons.forEach(function (button) { button.setAttribute("aria-expanded", String(!body.classList.contains("sidebar-collapsed"))); });
      storageSet("localStorage",
        "sidebar-state",
        body.classList.contains("sidebar-collapsed") ? "collapsed" : "expanded"
      );
    }

    const savedState = storageGet("localStorage", "sidebar-state");
    if (savedState === "collapsed") {
      body.classList.add("sidebar-collapsed");
    }
    toggleButtons.forEach(function (button) { button.setAttribute("aria-expanded", String(window.innerWidth >= 1280 && !body.classList.contains("sidebar-collapsed"))); });

    toggleButtons.forEach(function (button) {
      button.addEventListener("click", toggleSidebar);
    });
    if (sidebar) { sidebar.inert = window.innerWidth < 1280; }
    document.querySelectorAll("[data-sidebar-close]").forEach(function (button) { button.addEventListener("click", closeSidebar); });

    if (overlay) {
      overlay.addEventListener("click", closeSidebar);
    }

    window.addEventListener("resize", function () {
      if (!body.classList.contains("sidebar-open") || window.innerWidth >= 1280) {
        closeSidebar();
        toggleButtons.forEach(function (button) { button.setAttribute("aria-expanded", String(!body.classList.contains("sidebar-collapsed"))); });
      }
    });
  }

  function bindActionMenus() {
    function resetMenuPlacement(menu) {
      const panel = menu.querySelector("[data-action-menu-panel]");
      if (!panel) {
        return;
      }

      panel.classList.remove("bottom-full", "mb-2", "top-auto", "mt-0");
      panel.classList.add("top-full", "mt-2");
      panel.style.cssText = "";
    }

    function flipMenuIfNeeded(menu) {
      const panel = menu.querySelector("[data-action-menu-panel]");
      if (!panel) {
        return;
      }

      resetMenuPlacement(menu);

      requestAnimationFrame(function () {
        if (!menu.open) { return; }
        const anchor = menu.querySelector("summary").getBoundingClientRect();
        panel.style.position = "fixed";
        panel.style.margin = "0";
        panel.style.right = "auto";
        panel.style.bottom = "auto";
        panel.style.maxHeight = "calc(100vh - 24px)";
        panel.style.overflowY = "auto";
        const bounds = panel.getBoundingClientRect();
        const viewportHeight = window.innerHeight;
        panel.style.left = Math.max(12, Math.min(anchor.right - bounds.width, window.innerWidth - bounds.width - 12)) + "px";
        panel.style.top = Math.max(12, anchor.bottom + bounds.height + 8 > viewportHeight - 12 ? anchor.top - bounds.height - 8 : anchor.bottom + 8) + "px";
      });
    }

    document.querySelectorAll("details[data-action-menu]").forEach(function (menu) {
      menu.addEventListener("toggle", function () {
        if (menu.open) {
          document.querySelectorAll("details[data-action-menu]").forEach(function (otherMenu) {
            if (otherMenu !== menu) {
              otherMenu.removeAttribute("open");
              resetMenuPlacement(otherMenu);
            }
          });

          flipMenuIfNeeded(menu);
        } else {
          resetMenuPlacement(menu);
        }
      });
    });

    document.addEventListener("click", function (event) {
      const activeMenu = event.target.closest("details[data-action-menu]");
      document.querySelectorAll("details[data-action-menu]").forEach(function (menu) {
        if (!activeMenu || menu !== activeMenu) {
          menu.removeAttribute("open");
          resetMenuPlacement(menu);
        }
      });
    });
    function reposition() {
      document.querySelectorAll("details[data-action-menu][open]").forEach(flipMenuIfNeeded);
    }
    window.addEventListener("resize", reposition);
    document.addEventListener("scroll", reposition, true);
  }

  function bindToastTriggers() {
    document.body.addEventListener("showToast", function (event) {
      const detail = event.detail || {};
      showToast(detail.message, detail.type || "success");
    });
  }

  function bindModalTriggers() {
    document.addEventListener("click", function (event) {
      const modalTrigger = event.target.closest("[data-modal-url]");
      if (modalTrigger) {
        event.preventDefault();
        openModal(modalTrigger.dataset.modalUrl);
        return;
      }

      const closeModalTrigger = event.target.closest("[data-close-modal]");
      if (closeModalTrigger) {
        event.preventDefault();
        closeModal();
        return;
      }

      const logoutTrigger = event.target.closest("[data-logout-url]");
      if (logoutTrigger) {
        event.preventDefault();
        logoutTrigger.disabled = true;
        requestJson(logoutTrigger.dataset.logoutUrl, { method: "POST" })
          .then(function () { window.location.href = "/accounts/login/"; })
          .catch(function (error) {
            logoutTrigger.disabled = false;
            showToast(stringifyError(error.data, error.response), "error");
          });
      }
    });

    document.addEventListener("submit", function (event) {
      const form = event.target.closest("form[data-api-form]");
      if (!form) {
        return;
      }

      event.preventDefault();
      submitApiForm(form);
    });
  }

  function bindLoginForm() {
    const loginForm = byId("platform-login-form");
    if (!loginForm) {
      return;
    }

    loginForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      if (loginForm.dataset.submitting === "true") { return; }
      loginForm.dataset.submitting = "true";
      loginForm.setAttribute("aria-busy", "true");

      const submitButton = loginForm.querySelector('[type="submit"]');
      const username = loginForm.querySelector('[name="username"]');
      const password = loginForm.querySelector('[name="password"]');
      const banner = loginForm.querySelector("[data-form-error]");
      const originalButton = submitButton?.innerHTML || "";

      if (banner) {
        banner.classList.add("hidden");
        banner.textContent = "";
      }

      if (submitButton) {
        submitButton.disabled = true;
        submitButton.innerHTML = '<span class="cp-spinner mr-2" aria-hidden="true"></span> Signing in…';
      }

      try {
        await requestJson(loginForm.dataset.apiUrl || DEFAULT_LOGIN_URL, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            username: username ? username.value : "",
            password: password ? password.value : "",
          }),
        });

        loginForm.dataset.submitting = "false";
        window.location.href = loginForm.dataset.nextUrl || "/dashboard";
      } catch (error) {
        const message = stringifyError(error.data, error.response);
        if (banner) {
          banner.textContent = message;
          banner.classList.remove("hidden");
        }
        showToast(message, "error");
      } finally {
        loginForm.dataset.submitting = "false";
        loginForm.removeAttribute("aria-busy");
        if (submitButton) {
          submitButton.disabled = false;
          submitButton.innerHTML = originalButton;
        }
      }
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    bindSidebar();
    bindActionMenus();
    bindToastTriggers();
    bindModalTriggers();
    bindLoginForm();
    const savedSuccess = storageGet("sessionStorage", "control-plane-success");
    if (savedSuccess) {
      showToast(savedSuccess, "success");
      storageSet("sessionStorage", "control-plane-success", "");
    }
  });
  document.addEventListener("keydown", function (event) {
    const dialog = byId("modal-body")?.querySelector('[role="dialog"]');
    if (event.key === "Escape") {
      if (dialog) { event.preventDefault(); closeModal(); }
      document.querySelectorAll("details[data-action-menu]").forEach(function (menu) { menu.open = false; });
      if (document.body.classList.contains("sidebar-open")) { byId("sidebar-overlay")?.click(); }
    }
    const focusScope = dialog || (document.body.classList.contains("sidebar-open") ? byId("sidebar") : null);
    if (event.key !== "Tab" || !focusScope) { return; }
    const controls = Array.from(focusScope.querySelectorAll('input:not([type="hidden"]), select, textarea, button, a[href], [tabindex="0"]')).filter(function (element) { return !element.disabled && element.getClientRects().length; });
    if (!controls.length) { event.preventDefault(); focusScope.focus(); return; }
    const first = controls[0];
    const last = controls[controls.length - 1];
    if (event.shiftKey && (document.activeElement === first || document.activeElement === focusScope)) {
      event.preventDefault(); last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault(); first.focus();
    }
  });
  window.addEventListener("beforeunload", function (event) {
    if (document.querySelector('form[data-api-form][data-submitting="true"]')) {
      event.preventDefault();
      event.returnValue = "";
    }
  });
})();
