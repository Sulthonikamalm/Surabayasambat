(() => {
  const root = document.documentElement;
  const systemTheme = window.matchMedia("(prefers-color-scheme: dark)");
  const themeColor = document.querySelector('meta[name="theme-color"]');
  const themeKey = "surabayasambat-theme";
  const accessKey = "surabayasambat-access";
  const defaults = { scale: "normal", contrast: false, underline: false };
  const access = { ...defaults };
  let preference;

  try {
    const stored = localStorage.getItem(themeKey);
    if (stored === "light" || stored === "dark") preference = stored;
    const saved = JSON.parse(localStorage.getItem(accessKey));
    if (["small", "normal", "large"].includes(saved?.scale)) access.scale = saved.scale;
    access.contrast = saved?.contrast === true;
    access.underline = saved?.underline === true;
  } catch {
    // The controls still work when local storage is unavailable.
  }

  function applyTheme() {
    const theme = preference ?? (systemTheme.matches ? "dark" : "light");
    root.dataset.theme = theme;
    if (themeColor) themeColor.content = theme === "dark" ? "#121918" : "#f2f4f1";
    document.getElementById("theme-toggle")?.setAttribute("aria-pressed", String(theme === "dark"));
    window.dispatchEvent(new Event("surabayasambat:theme-changed"));
  }

  function applyAccess() {
    root.dataset.textScale = access.scale;
    root.dataset.contrast = String(access.contrast);
    root.dataset.underline = String(access.underline);
  }

  applyTheme();
  applyAccess();
  if (location.pathname === "/login") root.dataset.staffView = "login";
  systemTheme.addEventListener("change", () => {
    if (!preference) applyTheme();
  });

  document.addEventListener("DOMContentLoaded", () => {
    const toggle = document.getElementById("theme-toggle");
    if (!toggle) return;
    toggle.setAttribute("aria-pressed", String(root.dataset.theme === "dark"));
    toggle.classList.add("access-option");
    toggle.hidden = false;
    toggle.addEventListener("click", () => {
      preference = root.dataset.theme === "dark" ? "light" : "dark";
      try { localStorage.setItem(themeKey, preference); } catch {}
      applyTheme();
    });

    function node(tag, className, text) {
      const element = document.createElement(tag);
      if (className) element.className = className;
      if (text) element.textContent = text;
      return element;
    }

    function button(label, onClick) {
      const element = node("button", "access-option", label);
      element.type = "button";
      element.addEventListener("click", onClick);
      return element;
    }

    const menu = node("details", "access-menu");
    const trigger = node("summary", "access-trigger");
    const icon = node("span", "access-icon", "Aa");
    icon.setAttribute("aria-hidden", "true");
    trigger.setAttribute("aria-label", "Aksesibilitas");
    trigger.append(icon, node("span", "access-label", "Aksesibilitas"));
    const panel = node("div", "access-panel");
    const scale = node("fieldset", "access-scale");
    scale.append(node("legend", "", "Ukuran teks"));
    const scaleButtons = Object.fromEntries([
      ["small", "Kecil"], ["normal", "Standar"], ["large", "Besar"],
    ].map(([key, label]) => [key, button(label, () => saveAccess({ scale: key }))]));
    scale.append(node("div", "access-scale-options"));
    scale.lastChild.append(...Object.values(scaleButtons));

    const contrast = button("Kontras tinggi", () => saveAccess({ contrast: !access.contrast }));
    const underline = button("Garis bawahi tautan", () => saveAccess({ underline: !access.underline }));
    function syncForm() {
      for (const [key, control] of Object.entries(scaleButtons)) control.setAttribute("aria-pressed", String(key === access.scale));
      contrast.setAttribute("aria-pressed", String(access.contrast));
      underline.setAttribute("aria-pressed", String(access.underline));
    }
    function saveAccess(changes) {
      Object.assign(access, changes);
      try { localStorage.setItem(accessKey, JSON.stringify(access)); } catch {}
      applyAccess();
      syncForm();
    }

    const reset = button("Atur ulang", () => {
      saveAccess(defaults);
      preference = undefined;
      try { localStorage.removeItem(themeKey); } catch {}
      applyTheme();
    });
    toggle.before(menu);
    panel.append(node("strong", "access-title", "Aksesibilitas"), toggle, scale, contrast, underline, reset);
    menu.append(trigger, panel);
    syncForm();
    document.addEventListener("pointerdown", event => {
      if (menu.open && !menu.contains(event.target)) menu.open = false;
    });
    menu.addEventListener("keydown", event => {
      if (menu.open && event.key === "Escape") {
        menu.open = false;
        trigger.focus();
      }
    });
  });
})();
