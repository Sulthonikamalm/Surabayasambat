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

export async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  const request = { ...options, headers };
  delete request.json;
  if (Object.prototype.hasOwnProperty.call(options, "json")) {
    headers.set("Content-Type", "application/json");
    request.body = JSON.stringify(options.json);
  }

  let response;
  try {
    response = await fetch(path, request);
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
    if (response.status === 401 && !path.startsWith("/api/auth/")) window.location.replace("/login");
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
