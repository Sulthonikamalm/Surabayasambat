const URGENCY_ALIASES = {
  critical: "critical",
  kritis: "critical",
  urgent: "critical",
  high: "high",
  tinggi: "high",
  penting: "high",
  medium: "medium",
  sedang: "medium",
  low: "low",
  rendah: "low",
};

export function normalizeUrgency(value) {
  return URGENCY_ALIASES[String(value || "").trim().toLowerCase()] || "medium";
}

export function urgencyLabel(value) {
  return ({ critical: "Kritis", high: "Tinggi", medium: "Sedang", low: "Rendah" })[normalizeUrgency(value)];
}

export function formatNumber(value) {
  const number = Number(value);
  return Number.isFinite(number) ? new Intl.NumberFormat("id-ID").format(number) : "0";
}

export function formatPercent(value, digits = 0) {
  const number = Number(value);
  return Number.isFinite(number) ? `${number.toFixed(digits)}%` : "0%";
}

export function formatUsd(value) {
  const number = Number(value);
  return Number.isFinite(number)
    ? new Intl.NumberFormat("id-ID", { style: "currency", currency: "USD", minimumFractionDigits: 4 }).format(number)
    : "$0,0000";
}

export function formatDate(value, includeTime = true) {
  if (!value) return "Waktu belum tersedia";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Waktu belum tersedia";
  const options = includeTime
    ? { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Jakarta" }
    : { dateStyle: "medium", timeZone: "Asia/Jakarta" };
  return new Intl.DateTimeFormat("id-ID", options).format(date);
}

export function formatShortDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat("id-ID", { day: "2-digit", month: "short", timeZone: "Asia/Jakarta" }).format(date);
}

export function formatDuration(start, end = null) {
  if (!start) return "—";
  const startDate = new Date(start);
  const endDate = end ? new Date(end) : new Date();
  const seconds = Math.max(0, Math.round((endDate.getTime() - startDate.getTime()) / 1000));
  if (!Number.isFinite(seconds)) return "—";
  if (seconds < 60) return `${seconds} detik`;
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  if (minutes < 60) return `${minutes} m ${rest} d`;
  const hours = Math.floor(minutes / 60);
  return `${hours} j ${minutes % 60} m`;
}

export function shortText(value, maxLength = 140) {
  const text = String(value || "").replace(/\s+/g, " ").trim();
  if (text.length <= maxLength) return text;
  return `${text.slice(0, Math.max(0, maxLength - 1)).trim()}…`;
}

export function humanize(value, fallback = "Belum tersedia") {
  const text = String(value || "").trim();
  if (!text) return fallback;
  return text
    .replace(/[_-]+/g, " ")
    .toLowerCase()
    .replace(/\b\w/g, letter => letter.toUpperCase());
}

export function statusLabel(value) {
  const code = String(value || "IDLE").toUpperCase();
  return ({
    IDLE: "Siap",
    QUEUED: "Menunggu",
    PENDING: "Menunggu analisis",
    NOT_REQUESTED: "Belum dianalisis",
    RUNNING: "Berjalan",
    STOPPING: "Menghentikan",
    STOPPED: "Dihentikan",
    COMPLETED: "Selesai",
    SUCCEEDED: "Selesai",
    FAILED: "Gagal",
    CANCELLED: "Dibatalkan",
    PARTIAL: "Selesai sebagian",
    REVIEW_REQUIRED: "Perlu diperiksa",
    LEGACY: "Hasil lama",
  })[code] || humanize(code);
}

export function statusTone(value) {
  const code = String(value || "").toUpperCase();
  if (["RUNNING", "QUEUED", "STOPPING", "PENDING"].includes(code)) return "running";
  if (["FAILED", "CANCELLED"].includes(code)) return "failed";
  if (["COMPLETED", "SUCCEEDED", "STOPPED", "PARTIAL"].includes(code)) return "done";
  return "";
}
