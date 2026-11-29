(() => {
  const root = document.documentElement;
  const systemTheme = window.matchMedia("(prefers-color-scheme: dark)");
  const storageKey = "surabayasambat-theme";
  const themeColor = document.querySelector('meta[name="theme-color"]');
  let preference;

  try {
    const stored = window.localStorage.getItem(storageKey);
    if (stored === "light" || stored === "dark") preference = stored;
  } catch {
    // The theme toggle also works when browser storage is unavailable.
  }

  function applyTheme() {
    const theme = preference ?? (systemTheme.matches ? "dark" : "light");
    root.dataset.theme = theme;
    themeColor.content = root.dataset.theme === "dark" ? "#0e1918" : "#0a3d3a";
    document.getElementById("theme-toggle")?.setAttribute("aria-pressed", String(theme === "dark"));
    window.dispatchEvent(new Event("surabayasambat:theme-changed"));
  }

  applyTheme();
  systemTheme.addEventListener("change", () => {
    if (!preference) applyTheme();
  });

  document.addEventListener("DOMContentLoaded", () => {
    const toggle = document.getElementById("theme-toggle");
    toggle.setAttribute("aria-pressed", String(root.dataset.theme === "dark"));
    toggle.hidden = false;
    toggle.addEventListener("click", () => {
      preference = root.dataset.theme === "dark" ? "light" : "dark";
      try {
        window.localStorage.setItem(storageKey, preference);
      } catch {
        // Keep the current page themed even without persistent storage.
      }
      applyTheme();
    });
  });
})();
