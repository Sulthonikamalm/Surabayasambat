/**
 * Demo API layer for Vercel static deployment.
 * 
 * Routes API calls to static JSON files served by Vercel rewrites or direct fallback.
 * POST/PUT/DELETE calls are intercepted and return demo-mode responses.
 */

const DEMO_MODE = true;

const DIRECT_JSON_MAP = {
  "/api/analytics/dashboard": "/api/analytics_dashboard.json",
  "/api/analytics/summary": "/api/analytics_summary.json",
  "/api/acquisition/status": "/api/acquisition_status.json",
  "/api/acquisition/sources": "/api/acquisition_sources.json",
  "/api/acquisition/usage": "/api/usage.json",
  "/api/acquisition/monitoring-settings": "/api/monitoring-settings.json",
  "/api/acquisition/runs": "/api/acquisition_runs_page.json",
  "/api/acquisition/posts": "/api/posts.json",
  "/api/acquisition/comments": "/api/acquisition_comments.json",
  "/api/system/ai-status": "/api/ai-status.json",
  "/api/system/analysis-progress": "/api/analysis-progress.json",
  "/api/system/analysis-audit": "/api/analysis-audit.json",
  "/api/health": "/api/health.json",
  "/api/status": "/api/status.json",
  "/api/sync-status": "/api/sync-status.json",
  "/api/sources": "/api/sources.json",
  "/api/usage": "/api/usage.json",
  "/api/comments": "/api/comments.json",
  "/api/posts": "/api/posts.json",
  "/api/dashboard-init": "/api/dashboard-init.json",
  "/api/geospatial/candidates": "/api/geospatial_candidates.json",
};

function errorMessage(body, status) {
  const detail = body?.detail ?? body?.message ?? body?.error;
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const messages = detail.map(item => item?.msg || item?.message).filter(Boolean);
    if (messages.length) return messages.join("; ");
  }
  if (detail && typeof detail === "object") {
    const nested = detail.message || detail.error || detail.detail;
    if (typeof nested === "string" && nested.trim()) return nested;
  }
  if (status === 404) return "Layanan yang diminta belum tersedia.";
  if (status === 409) return "Tindakan belum dapat dilakukan karena proses lain masih berjalan.";
  if (status >= 500) return "Server mengalami kendala. Coba lagi setelah beberapa saat.";
  return `Permintaan gagal (${status}).`;
}

export function withQuery(path, params = {}) {
  const url = new URL(path, window.location.origin);
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    url.searchParams.set(key, String(value));
  }
  return `${url.pathname}${url.search}`;
}

/**
 * Map API paths to static JSON file paths.
 */
function resolveStaticPath(path) {
  const url = new URL(path, window.location.origin);
  const pathname = url.pathname;
  const page = url.searchParams.get("page");

  if (pathname === "/api/analytics/dashboard") {
    const pageNum = parseInt(page, 10);
    if (pageNum > 1 && pageNum <= 5) {
      return `/api/analytics_dashboard_page_${pageNum}.json`;
    }
    return `/api/analytics_dashboard.json`;
  }

  if (DIRECT_JSON_MAP[pathname]) {
    return DIRECT_JSON_MAP[pathname];
  }

  return pathname;
}

export async function api(path, options = {}) {
  const method = (options.method || "GET").toUpperCase();

  // Intercept write operations in demo mode
  if (DEMO_MODE && method !== "GET") {
    window.dispatchEvent(new CustomEvent("surabayasambat:connection", { detail: { reachable: true } }));

    if (path.includes("/api/system/ai-status") && method === "PUT") {
      return { ai_enabled: false, model_connected: false, demo_mode: true };
    }
    if (path.includes("/api/system/analyze-pending")) {
      throw new Error("Analisis AI memerlukan server lokal dengan Ollama. Ini adalah mode demo.");
    }
    if (path.includes("/api/acquisition/fetch-latest") || path.includes("/api/scrape")) {
      throw new Error("Pengambilan data memerlukan server lokal dengan token Apify. Ini adalah mode demo.");
    }
    if (path.includes("/api/acquisition/stop")) {
      return { success: true, message: "Demo mode" };
    }
    if (path.includes("/api/acquisition/sources") && method === "POST") {
      throw new Error("Menambah sumber memerlukan server lokal. Ini adalah mode demo.");
    }
    if (path.includes("/api/acquisition/sources") && method === "DELETE") {
      throw new Error("Menghapus sumber memerlukan server lokal. Ini adalah mode demo.");
    }
    if (path.includes("/api/acquisition/monitoring-settings") && method === "PUT") {
      throw new Error("Mengubah pengaturan monitoring memerlukan server lokal. Ini adalah mode demo.");
    }
    if (path.includes("/api/system/analysis-audit") && path.includes("/feedback")) {
      return { success: true, message: "Demo mode" };
    }

    return { success: true, demo_mode: true };
  }

  const resolvedPath = resolveStaticPath(path);

  const headers = new Headers(options.headers || {});
  const request = { ...options, headers };
  delete request.json;
  delete request.method;

  let response;
  try {
    response = await fetch(resolvedPath, { headers, signal: options.signal });
    window.dispatchEvent(new CustomEvent("surabayasambat:connection", { detail: { reachable: true } }));
  } catch (error) {
    if (error?.name === "AbortError") throw error;
    window.dispatchEvent(new CustomEvent("surabayasambat:connection", { detail: { reachable: false } }));
    throw new Error(navigator.onLine
      ? "Server SurabayaSambat belum dapat dihubungi."
      : "Koneksi terputus. Periksa jaringan lalu coba lagi.");
  }

  let body = null;
  if (response.status !== 204) {
    const contentType = response.headers.get("content-type") || "";
    try {
      body = contentType.includes("json") ? await response.json() : await response.text();
    } catch (_) {
      body = null;
    }
  }
  if (!response.ok) {
    const error = new Error(errorMessage(body, response.status));
    error.status = response.status;
    error.body = body;
    throw error;
  }
  return body;
}

export async function submitOnce(button, action, busyLabel = "Memproses…") {
  if (!button || button.disabled) return undefined;
  const original = button.textContent;
  button.disabled = true;
  button.textContent = busyLabel;
  try {
    return await action();
  } finally {
    button.disabled = false;
    button.textContent = original;
  }
}
