import { api } from "./api.js";
import { el, loading } from "./dom.js";
import { mountAnalysis } from "./views/analysis.js?v=20261202-24";
import { mountMonitoring } from "./views/monitoring.js?v=20261130-11";
import { mountAiAnalysis } from "./views/ai-analysis.js?v=20261130-12";
import { mountAssignments } from "./views/assignments.js?v=20261202-24";

const mount = document.getElementById("app-content");
const main = document.getElementById("main-content");
const dialog = document.getElementById("app-dialog");
const dialogContent = document.getElementById("dialog-content");
const offlineBanner = document.getElementById("offline-banner");
const headerStatus = document.getElementById("header-status");

const VIEW_META = {
  analysis: { title: "Analisis Masalah", mount: mountAnalysis },
  monitoring: { title: "Monitoring Data", mount: mountMonitoring },
  "ai-analysis": { title: "Analisis AI", mount: mountAiAnalysis },
  assignments: { title: "Penugasan", mount: mountAssignments },
};

let currentCleanup = null;
let renderSequence = 0;
let apiReachable = false;

const context = {
  mount: null,
  toast,
  openDialog,
  closeDialog,
  confirm: confirmAction,
  setHeaderStatus(message) {
    headerStatus.textContent = message || "SurabayaSambat siap";
  },
  dataChanged(source) {
    window.dispatchEvent(new CustomEvent("surabayasambat:data-changed", { detail: { source } }));
  },
};

function activeView() {
  const raw = window.location.hash.replace(/^#/, "").split("?")[0]
    || (window.location.pathname === "/penugasan" ? "assignments" : "");
  return VIEW_META[raw] && (context.user?.role !== "OPERATOR" || raw === "analysis") ? raw : "analysis";
}

async function renderView() {
  const sequence = ++renderSequence;
  const view = activeView();
  const meta = VIEW_META[view];
  const currentHash = window.location.hash.replace(/^#/, "");
  if (window.location.pathname === "/penugasan") {
    const query = currentHash.includes("?") ? currentHash.slice(currentHash.indexOf("?")) : window.location.search;
    window.history.replaceState(null, "", `/dashboard#${view}${query}`);
  } else if (currentHash.split("?")[0] !== view) {
    window.history.replaceState(null, "", `#${view}`);
  }

  currentCleanup?.();
  currentCleanup = null;
  closeDialog();
  document.querySelectorAll("[data-view]").forEach(link => {
    const active = link.dataset.view === view;
    link.classList.toggle("active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  document.title = `${meta.title} — SurabayaSambat`;
  headerStatus.hidden = view === "analysis";
  headerStatus.textContent = "Memuat data…";

  const routeMount = el("div", { className: "route-view", dataset: { view, sequence } }, [loading()]);
  mount.replaceChildren(routeMount);
  const routeContext = Object.create(context);
  routeContext.mount = routeMount;
  window.scrollTo({ top: 0, behavior: "auto" });
  try {
    const cleanup = await meta.mount(routeContext);
    if (sequence !== renderSequence) {
      if (typeof cleanup === "function") cleanup();
      return;
    }
    currentCleanup = typeof cleanup === "function" ? cleanup : null;
    main.focus({ preventScroll: true });
  } catch (error) {
    if (sequence !== renderSequence || error?.name === "AbortError") return;
    routeMount.replaceChildren(el("section", { className: "surface error-state", role: "alert" }, [
      el("div", {}, [
        el("h2", { text: "Tampilan belum dapat dibuka" }),
        el("p", { text: error?.message || "Terjadi kendala saat menyiapkan halaman." }),
        el("button", { className: "button button-secondary section-gap", type: "button", text: "Coba lagi", onClick: renderView }),
      ]),
    ]));
    headerStatus.textContent = "Terjadi kendala";
  }
}

function openDialog({ title, description = "", body = [], actions = [] }) {
  const closeButton = el("button", { className: "icon-button", type: "button", text: "Tutup", ariaLabel: "Tutup dialog", onClick: closeDialog });
  const content = el("div", {}, [
    el("header", { className: "dialog-header" }, [
      el("div", {}, [el("h2", { id: "dialog-title", text: title }), description ? el("p", { text: description }) : null]),
      closeButton,
    ]),
    el("div", { className: "dialog-body" }, body),
    el("footer", { className: "dialog-actions" }, [
      el("button", { className: "button button-secondary", type: "button", text: "Tutup", onClick: closeDialog }),
      actions,
    ]),
  ]);
  dialogContent.replaceChildren(content);
  dialog.showModal();
  closeButton.focus();
}

function confirmAction({ title, message, confirmLabel = "Lanjutkan", danger = false, onConfirm }) {
  const cancel = el("button", { className: "button button-secondary", type: "button", text: "Batal", onClick: closeDialog });
  const confirmButton = el("button", {
    className: `button ${danger ? "button-danger" : "button-primary"}`,
    type: "button",
    text: confirmLabel,
    onClick: () => onConfirm?.(confirmButton),
  });
  const content = el("div", {}, [
    el("header", { className: "dialog-header" }, [
      el("div", {}, [el("h2", { id: "dialog-title", text: title }), el("p", { text: message })]),
    ]),
    el("footer", { className: "dialog-actions" }, [cancel, confirmButton]),
  ]);
  dialogContent.replaceChildren(content);
  dialog.showModal();
  cancel.focus();
}

function closeDialog() {
  if (dialog.open) dialog.close();
  dialogContent.replaceChildren();
}

function toast(message, isError = false) {
  const region = document.getElementById("toast-region");
  const item = el("div", { className: `toast${isError ? " error" : ""}`, role: isError ? "alert" : "status", text: message });
  region.append(item);
  window.setTimeout(() => item.remove(), 5000);
}

function updateConnection() {
  offlineBanner.hidden = apiReachable || navigator.onLine;
}

window.addEventListener("surabayasambat:connection", event => {
  apiReachable = Boolean(event.detail?.reachable);
  updateConnection();
});

window.addEventListener("hashchange", renderView);
window.addEventListener("online", updateConnection);
window.addEventListener("offline", updateConnection);
dialog.addEventListener("cancel", event => {
  event.preventDefault();
  closeDialog();
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && dialog.open) closeDialog();
});

updateConnection();
api("/api/health")
  .then(health => {
    if (health.simulation_demo === true) document.getElementById("demo-session").hidden = false;
  })
  .catch(() => {});
try {
  context.user = await api("/api/auth/me");
  if (context.user.role === "OPERATOR") {
    document.querySelectorAll("[data-admin-only]").forEach(node => node.remove());
    document.querySelector(".staff-session-link[href='/account']").textContent = "Akun Saya";
  }
  renderView();
} catch (error) {
  if (error.status === 401) location.replace("/login");
  else mount.replaceChildren(el("p", { role: "alert", text: error.message }));
}
