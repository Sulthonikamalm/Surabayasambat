import { api, submitOnce, withQuery } from "../api.js";
import {
  badge,
  el,
  errorState,
  pageHeading,
  safeHttpUrl,
  surfaceHeader,
} from "../dom.js";
import {
  formatDate,
  formatNumber,
  formatPercent,
  humanize,
  statusLabel,
  statusTone,
  urgencyLabel,
} from "../format.js";

const ACTIVE_STATUSES = new Set(["QUEUED", "RUNNING", "PENDING", "STOPPING"]);
const FINAL_STATUSES = new Set(["COMPLETED", "SUCCEEDED", "FAILED", "PARTIAL", "CANCELLED"]);
const PAGE_SIZE = 10;

function count(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

function upper(value, fallback = "IDLE") {
  return String(value || fallback).toUpperCase();
}

function isActive(value) {
  return ACTIVE_STATUSES.has(upper(value));
}

function predictionOf(item) {
  return item?.prediction || item?.analysis?.prediction || null;
}

function auditCounts(payload) {
  return payload?.counts || {};
}

function analysisStatusLabel(value) {
  const code = upper(value, "NOT_REQUESTED");
  return ({
    NOT_REQUESTED: "Belum dianalisis",
    PENDING: "Menunggu giliran",
    QUEUED: "Menunggu giliran",
    RUNNING: "Sedang dianalisis",
    COMPLETED: "Sudah dianalisis",
    SUCCEEDED: "Sudah dianalisis",
    LEGACY: "Hasil lama—belum diperiksa",
    REVIEW_REQUIRED: "Model cadangan—perlu dicek",
    FAILED: "Analisis gagal",
  })[code] || statusLabel(code);
}

function analysisStatusTone(value) {
  const code = upper(value);
  if (["PENDING", "QUEUED", "RUNNING"].includes(code)) return "running";
  if (["COMPLETED", "SUCCEEDED"].includes(code)) return "done";
  if (["LEGACY", "REVIEW_REQUIRED"].includes(code)) return "review";
  if (code === "FAILED") return "failed";
  return "";
}

function readableIssue(value) {
  const key = upper(value, "");
  const translated = ({
    EVIDENCE_NOT_EXACT: "Kutipan bukti tidak ditemukan persis di komentar.",
    EVIDENCE_MISSING: "AI belum menunjukkan kutipan yang membuktikan masalah.",
    LOCATION_NOT_EXACT: "Teks lokasi tidak ditemukan persis di komentar.",
    LOCATION_MISSING: "Komentar tidak menyebut lokasi yang cukup jelas.",
    HIGH_RISK_URGENCY: "Urgensi tinggi perlu diperiksa manusia.",
    NO_EXPLICIT_LOCATION: "Lokasi belum disebut secara jelas.",
    FALLBACK_USED: "Model cadangan digunakan karena model utama tidak siap.",
    SCHEMA_INVALID: "Susunan jawaban AI tidak lengkap.",
    PROVIDER_ATTEMPT_FAILED: "Model sempat gagal membaca komentar ini.",
  })[key];
  if (translated) return translated;
  const source = String(value || "").replace(/Sahabat-AI/gi, "Sambat-AI").trim();
  return /[\s.]/.test(source) ? source : humanize(source, "Hasil ini perlu diperiksa.");
}

function groundingState(item, prediction) {
  const grounding = item?.grounding || {};
  const raw = String(grounding.label || grounding.level || grounding.status || "").toLowerCase();
  const issues = Array.isArray(grounding.issues)
    ? grounding.issues.map(readableIssue)
    : Array.isArray(grounding.reasons)
      ? grounding.reasons.map(readableIssue)
      : [];

  if (isLegacyPrediction(item, prediction)) {
    return { key: "review", label: "Perlu dicek", explanation: "Hasil berasal dari sistem lama dan belum dinilai dengan pemeriksaan Sambat-AI saat ini.", issues };
  }
  if (item?.quality_state === "AI_OUTDATED") {
    return { key: "review", label: "Versi AI lama", explanation: "Hasil ini dibuat dengan aturan AI sebelumnya. Jalankan pemeriksaan ulang agar memakai versi saat ini.", issues };
  }
  if (prediction?.fallback_used) {
    return { key: "review", label: "Perlu dicek", explanation: "Model cadangan digunakan, jadi hasil perlu dibandingkan lagi dengan komentar asli.", issues };
  }

  if (raw.includes("strong") || raw.includes("kuat") || raw === "grounded") {
    return { key: "strong", label: "Dukungan bukti kuat", explanation: "Kutipan utama ditemukan kembali di komentar asli.", issues };
  }
  if (raw.includes("weak") || raw.includes("lemah") || raw.includes("ungrounded")) {
    return { key: "weak", label: "Dukungan bukti lemah", explanation: "Hasil belum memiliki bukti teks yang cukup. Jangan langsung dijadikan kesimpulan.", issues };
  }
  if (raw.includes("review") || raw.includes("check") || raw.includes("perlu")) {
    return { key: "review", label: "Perlu dicek", explanation: "Ada bagian yang sebaiknya dibandingkan lagi dengan komentar asli.", issues };
  }

  const evidence = Array.isArray(prediction?.evidence_spans) ? prediction.evidence_spans : [];
  const hasGroundedEvidence = grounding.evidence_exact === true || (grounding.evidence_exact == null && evidence.length > 0);
  if (prediction?.schema_valid === false || (prediction?.is_complaint && !hasGroundedEvidence)) {
    return { key: "weak", label: "Dukungan bukti lemah", explanation: "Hasil belum memiliki bukti teks yang cukup. Jangan langsung dijadikan kesimpulan.", issues };
  }
  if (prediction?.needs_human_review || prediction?.fallback_used || issues.length) {
    return { key: "review", label: "Perlu dicek", explanation: "Ada bagian yang sebaiknya dibandingkan lagi dengan komentar asli.", issues };
  }
  return { key: "strong", label: "Dukungan bukti kuat", explanation: "Kutipan utama ditemukan kembali di komentar asli.", issues };
}

function groundingBadge(state) {
  return badge(state.label, state.key === "strong" ? "done" : state.key === "weak" ? "failed" : "review");
}

function selectedFeedback(item, prediction) {
  return String(item?.human_feedback || prediction?.human_feedback || "").toLowerCase();
}

function isLegacyPrediction(item, prediction) {
  const identity = [
    item?.provenance,
    item?.analysis_source,
    prediction?.model_provider,
    prediction?.model_id,
    prediction?.prompt_version,
  ].filter(Boolean).join(" ").toLowerCase();
  return Boolean(
    item?.quality_state === "HASIL_LAMA"
    || item?.is_legacy
    || prediction?.is_legacy
    || /legacy|migrat|baseline-import/.test(identity)
  );
}

function resultColumnLabel(item, prediction) {
  if (!prediction) return "Status analisis";
  if (isLegacyPrediction(item, prediction)) return "Hasil lama";
  if (item?.quality_state === "AI_OUTDATED") return "Hasil AI versi sebelumnya";
  if (prediction.fallback_used) return "Petunjuk model cadangan";
  return "Hasil Sambat-AI";
}

function estimatedDuration(batch, averageLatencyMs) {
  const milliseconds = count(averageLatencyMs);
  if (!milliseconds || !batch) return "";
  const totalMinutes = Math.max(1, Math.round(milliseconds * batch / 60000));
  return `; perkiraan sekitar ${formatNumber(totalMinutes)} menit berdasarkan proses sebelumnya`;
}

export async function mountAiAnalysis(ctx) {
  const state = {
    ai: null,
    progress: null,
    audit: { items: [], counts: {}, total: 0, page: 1, pages: 1 },
    filters: { status: "", verdict: "", search: "", page: 1, per_page: PAGE_SIZE },
    scope: "new",
    batchSize: 10,
    autoContinue: false,
  };
  let disposed = false;
  let polling = false;
  let pollTimer = null;
  let lastRunStatus = "IDLE";

  const controlMount = el("section", { className: "surface ai-workbench", id: "ai-control-section" });
  const progressMount = el("section", { className: "surface progress-card", id: "analysis-progress-section" });
  const summaryMount = el("section", { id: "ai-summary-section", ariaLabel: "Ringkasan pemeriksaan AI" });
  const auditMount = el("section", { className: "surface", id: "ai-audit-section" });

  ctx.mount.replaceChildren(el("div", { className: "section-stack" }, [
    pageHeading(
      "Analisis AI",
      "Periksa Cara AI Membaca Komentar",
      "Aktifkan Sambat-AI, jalankan analisis, lalu bandingkan hasilnya dengan komentar asli. Hasil yang meragukan selalu ditandai agar tidak langsung dianggap benar.",
      [el("a", { className: "button button-secondary", href: "#monitoring", text: "Kembali ke Monitoring Data" })],
    ),
    controlMount,
    progressMount,
    summaryMount,
    auditMount,
  ]));

  renderLoading();

  function dispose() {
    if (disposed) return;
    disposed = true;
    window.clearTimeout(pollTimer);
    window.removeEventListener("hashchange", stopWhenLeavingView);
  }

  function stopWhenLeavingView() {
    if (window.location.hash.replace(/^#/, "").split("?")[0] !== "ai-analysis") dispose();
  }
  window.addEventListener("hashchange", stopWhenLeavingView);

  function renderLoading() {
    controlMount.replaceChildren(surfaceHeader("Sambat-AI"), el("div", { className: "loading-state" }, [el("p", { text: "Memeriksa sambungan AI…" })]));
    progressMount.replaceChildren(surfaceHeader("Progress Analisis"), el("div", { className: "loading-state" }, [el("p", { text: "Memuat proses terakhir…" })]));
    summaryMount.replaceChildren(el("div", { className: "summary-grid ai-summary-grid" }, [0, 1, 2, 3].map(() => el("div", { className: "summary-card" }))));
    auditMount.replaceChildren(surfaceHeader("Komentar dan Hasil AI"), el("div", { className: "loading-state" }, [el("p", { text: "Memuat komentar…" })]));
  }

  async function loadInitial() {
    const [aiResult, progressResult, auditResult] = await Promise.allSettled([
      api("/api/system/ai-status"),
      api("/api/system/analysis-progress"),
      requestAudit(),
    ]);
    if (disposed) return;
    if (aiResult.status === "fulfilled") state.ai = aiResult.value;
    else controlMount.replaceChildren(errorState(aiResult.reason?.message, loadInitial));
    if (progressResult.status === "fulfilled") state.progress = progressResult.value;
    else progressMount.replaceChildren(errorState(progressResult.reason?.message, loadInitial));
    if (auditResult.status === "fulfilled") state.audit = normalizeAudit(auditResult.value);
    else auditMount.replaceChildren(errorState(auditResult.reason?.message, loadAudit));

    if (state.ai) renderControl();
    if (state.progress) renderProgress();
    if (auditResult.status === "fulfilled") {
      renderSummary();
      renderAudit();
    }
    lastRunStatus = upper(state.progress?.status);
    updateHeader();
    schedulePoll(isActive(state.progress?.status) ? 1200 : 7000);
  }

  function normalizeAudit(payload) {
    const total = count(payload?.total ?? payload?.counts?.total_comments);
    const perPage = count(payload?.per_page) || PAGE_SIZE;
    return {
      ...payload,
      items: Array.isArray(payload?.items) ? payload.items : [],
      counts: auditCounts(payload),
      total,
      page: count(payload?.page) || state.filters.page,
      per_page: perPage,
      pages: count(payload?.pages) || Math.max(1, Math.ceil(total / perPage)),
    };
  }

  async function requestAudit() {
    return api(withQuery("/api/system/analysis-audit", state.filters));
  }

  async function loadAudit({ scroll = false } = {}) {
    auditMount.setAttribute("aria-busy", "true");
    try {
      state.audit = normalizeAudit(await requestAudit());
      renderSummary();
      renderAudit();
      if (scroll) auditMount.scrollIntoView({ block: "start" });
    } catch (error) {
      auditMount.replaceChildren(errorState(error.message, loadAudit));
    } finally {
      auditMount.removeAttribute("aria-busy");
    }
  }

  function renderControl() {
    const ai = state.ai || {};
    const counts = auditCounts(state.audit);
    const waitingNew = count(counts.waiting_new ?? state.progress?.eligible_new_count ?? state.progress?.not_requested_count);
    const waitingArchive = count(counts.waiting_archive ?? state.progress?.eligible_archive_count);
    const waitingByScope = {
      new: waitingNew,
      all: waitingNew + waitingArchive,
      legacy: count(counts.legacy_unverified),
      outdated: count(counts.primary_outdated),
      fallback: count(counts.fallback_review),
      failed: count(counts.failed),
    };
    const waiting = waitingByScope[state.scope] ?? waitingNew;
    const batch = Math.min(state.batchSize, waiting);
    const running = isActive(state.progress?.status);

    const toggle = el("input", {
      id: "ai-enabled-toggle",
      type: "checkbox",
      checked: Boolean(ai.ai_enabled),
      ariaLabel: "Aktifkan analisis AI",
    });
    toggle.addEventListener("change", () => updateAiStatus(toggle));

    const scope = el("select", { id: "ai-analysis-scope", name: "scope", disabled: running }, [
      el("option", { value: "new", text: `Komentar baru (${formatNumber(waitingNew)} menunggu)`, selected: state.scope === "new" }),
      el("option", { value: "all", text: `Semua yang belum dianalisis, termasuk arsip (${formatNumber(waitingNew + waitingArchive)})`, selected: state.scope === "all" }),
      el("option", { value: "legacy", text: `Periksa ulang hasil lama (${formatNumber(counts.legacy_unverified)})`, selected: state.scope === "legacy" }),
      el("option", { value: "outdated", text: `Periksa ulang hasil AI versi sebelumnya (${formatNumber(counts.primary_outdated)})`, selected: state.scope === "outdated" }),
      el("option", { value: "fallback", text: `Ulangi hasil model cadangan (${formatNumber(counts.fallback_review)})`, selected: state.scope === "fallback" }),
      el("option", { value: "failed", text: `Coba lagi analisis gagal (${formatNumber(counts.failed)})`, selected: state.scope === "failed" }),
    ]);
    scope.addEventListener("change", () => {
      state.scope = scope.value;
      renderControl();
    });

    const batchSize = el("select", { id: "ai-batch-size", name: "batch_size", disabled: running }, [
      option("10", "10 komentar (paling aman)", state.batchSize),
      option("25", "25 komentar", state.batchSize),
      option("50", "50 komentar", state.batchSize),
      option("100", "100 komentar", state.batchSize),
      option("0", "🚀 Semua komentar (tinggal tidur)", state.batchSize),
    ]);
    batchSize.addEventListener("change", () => {
      const selected = Number(batchSize.value);
      state.batchSize = selected;
      state.autoContinue = selected === 0;
      renderControl();
    });

    const effectiveBatch = state.batchSize === 0 ? waiting : batch;
    const buttonText = state.batchSize === 0
      ? (waiting > 0 ? `🚀 Mulai analisis semua ${formatNumber(waiting)} komentar` : "Semua komentar sudah diproses")
      : (batch > 0 ? `Mulai analisis ${formatNumber(batch)} komentar` : "Semua komentar sudah diproses");
    const analyzeButton = el("button", {
      className: "button button-primary ai-start-button",
      type: "button",
      text: buttonText,
      disabled: (state.batchSize === 0 ? waiting === 0 : batch === 0) || !ai.ai_enabled || !ai.available || running,
      onClick: event => startAnalysis(event.currentTarget),
    });

    const availability = ai.available
      ? el("span", { className: "ai-availability ready", text: "Sambat-AI tersambung" })
      : el("span", { className: "ai-availability unavailable", text: "Sambat-AI belum tersambung" });

    controlMount.replaceChildren(
      surfaceHeader("Sambat-AI", "Satu sakelar untuk menentukan apakah komentar baru boleh dianalisis."),
      el("div", { className: "ai-control-layout" }, [
        el("div", { className: "ai-switch-panel" }, [
          el("div", { className: "ai-control" }, [
            el("label", { className: "switch", htmlFor: "ai-enabled-toggle" }, [toggle, el("span", { className: "switch-track", "aria-hidden": "true" })]),
            el("div", { className: "ai-message" }, [
              el("strong", { text: `Analisis AI ${ai.ai_enabled ? "aktif" : "tidak aktif"}` }),
              el("span", { text: ai.ai_enabled
                ? "Komentar baru boleh dianalisis. Data asli tidak pernah diubah."
                : "Komentar tetap dikumpulkan, tetapi AI tidak akan membacanya." }),
            ]),
          ]),
          availability,
          el("p", { className: "ai-provider-note", text: ai.available
            ? `Mesin utama: ${ai.provider || "Ollama"} · ${ai.model_id || "Sambat-AI"}`
            : "Buka Ollama terlebih dahulu. Pengambilan data tetap dapat digunakan." }),
        ]),
        el("div", { className: "ai-run-panel" }, [
          el("div", { className: "ai-run-options" }, [
            el("div", { className: "field" }, [
              el("label", { htmlFor: "ai-analysis-scope", text: "Komentar yang ingin diproses" }),
              scope,
            ]),
            el("div", { className: "field" }, [
              el("label", { htmlFor: "ai-batch-size", text: "Jumlah per putaran" }),
              batchSize,
            ]),
          ]),
          analyzeButton,
          el("p", { className: "field-help", text: waiting > 0
            ? (state.batchSize === 0
              ? `${formatNumber(waiting)} komentar menunggu. Semua akan diproses otomatis satu per satu${estimatedDuration(waiting, counts.average_latency_ms)}. Anda boleh meninggalkan halaman ini.`
              : `${formatNumber(waiting)} komentar menunggu. Putaran ini akan mengambil ${formatNumber(batch)} komentar${estimatedDuration(batch, counts.average_latency_ms)}.`)
            : "Tidak ada komentar yang menunggu dalam pilihan ini." }),
          state.scope === "all" && waitingArchive > 0
            ? el("div", { className: "notice ai-scope-notice", text: `Pilihan ini juga mengambil komentar arsip. Hanya ${formatNumber(batch)} komentar diproses per putaran agar komputer tetap lancar.` })
            : state.scope === "legacy" && waiting > 0
              ? el("div", { className: "notice ai-scope-notice", text: "Hasil lama tidak langsung dipercaya. Hasil tersebut hanya diganti bila Sambat-AI baru lolos pemeriksaan bukti." })
              : state.scope === "outdated" && waiting > 0
                ? el("div", { className: "notice ai-scope-notice", text: "Hasil ini dibuat dengan prompt lama. Pemeriksaan ulang memakai aturan negasi, dialek, dan anti-halusinasi terbaru." })
              : state.scope === "fallback" && waiting > 0
                ? el("div", { className: "notice ai-scope-notice", text: "Model cadangan hanyalah petunjuk. Jalankan ulang saat Sambat-AI tersambung untuk memperoleh hasil yang dapat diperiksa." })
                : null,
        ]),
      ]),
    );
  }

  async function updateAiStatus(toggle) {
    const enabled = toggle.checked;
    toggle.disabled = true;
    try {
      state.ai = await api("/api/system/ai-status", { method: "PUT", json: { enabled } });
      renderControl();
      updateHeader();
      ctx.toast(enabled
        ? "Analisis AI diaktifkan. Komentar baru siap masuk antrean."
        : "Analisis AI dimatikan. Pengambilan data tetap berjalan.");
    } catch (error) {
      toggle.checked = !enabled;
      toggle.disabled = false;
      ctx.toast(error.message, true);
    }
  }

  async function startAnalysis(button) {
    await submitOnce(button, async () => {
      try {
        const effectiveLimit = state.batchSize === 0 ? 10000 : state.batchSize;
        state.progress = await api("/api/system/analyze-pending", {
          method: "POST",
          json: {
            limit: effectiveLimit,
            include_baseline: state.scope === "all",
            scope: state.scope === "new" ? "recent" : state.scope,
          },
        });
        lastRunStatus = upper(state.progress?.status);
        renderControl();
        renderProgress();
        updateHeader();
        const msg = state.batchSize === 0
          ? `🚀 ${formatNumber(state.progress?.requested_count)} komentar masuk antrean. Proses berjalan otomatis—Anda boleh meninggalkan halaman ini.`
          : `${formatNumber(state.progress?.requested_count)} komentar masuk antrean analisis.`;
        ctx.toast(msg);
        schedulePoll(500);
      } catch (error) {
        ctx.toast(error.message, true);
      }
    }, "Menyiapkan komentar…");
  }

  function renderProgress() {
    const progress = state.progress || {};
    const percentage = Math.max(0, Math.min(100, count(progress.progress_percent)
      || (count(progress.requested_count) ? Math.round(count(progress.processed_count) / count(progress.requested_count) * 100) : 0)));
    const active = isActive(progress.status);
    const message = progress.error_message || (active
      ? "Sambat-AI sedang membaca komentar satu per satu. Kegagalan satu komentar tidak menghentikan yang lain."
      : progress.finished_at
        ? `Proses terakhir selesai ${formatDate(progress.finished_at)}.`
        : "Belum ada proses analisis yang berjalan.");

    progressMount.replaceChildren(
      surfaceHeader("Progress Analisis", progress.run_id ? "Proses terbaru" : "Status saat ini"),
      el("div", { className: "progress-main" }, [
        el("div", { className: "progress-heading" }, [
          el("strong", {}, [active ? el("span", { className: "busy-dot", "aria-hidden": "true" }) : null, statusLabel(progress.status)]),
          el("span", { text: formatPercent(percentage) }),
        ]),
        el("progress", { className: "progress-bar", max: 100, value: percentage, ariaLabel: `Progress analisis ${formatPercent(percentage)}` }),
        el("p", { className: "section-subtitle", text: message }),
      ]),
      el("div", { className: "progress-stats ai-progress-stats" }, [
        progressStat("Masuk antrean", progress.requested_count),
        progressStat("Selesai dibaca", progress.processed_count),
        progressStat("Berhasil", progress.succeeded_count),
        progressStat("Gagal", progress.failed_count),
        progressStat("Pakai model cadangan", progress.fallback_count),
      ]),
    );
  }

  function progressStat(label, value) {
    return el("div", { className: "progress-stat" }, [
      el("span", { text: label }),
      el("strong", { text: formatNumber(value) }),
    ]);
  }

  function renderSummary() {
    const counts = auditCounts(state.audit);
    const waiting = count(counts.waiting_new ?? state.progress?.eligible_new_count)
      + count(counts.waiting_archive ?? state.progress?.eligible_archive_count);
    const needsCheck = count(counts.grounded_review) + count(counts.grounded_weak);
    const hasPrimaryValid = Object.prototype.hasOwnProperty.call(counts, "primary_valid");
    summaryMount.replaceChildren(
      el("div", { className: "summary-grid ai-summary-grid" }, [
        summaryCard("Semua komentar", counts.total_comments ?? state.audit.total, "Data yang dapat diperiksa", ""),
        summaryCard("Hasil tersedia", counts.analyzed, "Termasuk hasil lama dan model cadangan", "analyzed"),
        hasPrimaryValid
          ? summaryCard("Hasil AI utama", counts.primary_valid, "Lolos pemeriksaan awal; tetap dapat Anda cek", "located")
          : summaryCard("Perlu diperiksa", needsCheck, "Bukti belum cukup kuat", "review"),
        summaryCard("Belum dianalisis", waiting, `${formatNumber(counts.waiting_archive)} dari arsip`, "waiting"),
      ]),
      el("div", { className: "grounding-summary" }, [
        groundingSummaryItem("Dukungan bukti kuat", counts.grounded_strong, "strong"),
        groundingSummaryItem("Perlu dicek", counts.grounded_review, "review"),
        groundingSummaryItem("Dukungan bukti lemah", counts.grounded_weak, "weak"),
        groundingSummaryItem("Analisis gagal", counts.failed, "failed"),
      ]),
    );
  }

  function summaryCard(label, value, helper, tone) {
    return el("div", { className: "summary-card", dataset: tone ? { tone } : {} }, [
      el("span", { text: label }),
      el("strong", { text: formatNumber(value) }),
      el("small", { text: helper }),
    ]);
  }

  function groundingSummaryItem(label, value, tone) {
    return el("div", { className: `grounding-summary-item grounding-${tone}` }, [
      el("span", { text: label }),
      el("strong", { text: formatNumber(value) }),
    ]);
  }

  function renderAudit() {
    const items = state.audit.items || [];
    const filterForm = auditFilters();
    const list = el("div", { className: "audit-list" });
    if (!items.length) {
      list.append(el("div", { className: "empty-state" }, [el("div", {}, [
        el("h2", { text: "Tidak ada komentar yang cocok" }),
        el("p", { text: "Coba hapus kata pencarian atau pilih status lain." }),
      ])]));
    } else {
      for (const item of items) list.append(auditCard(item));
    }

    auditMount.replaceChildren(
      surfaceHeader(
        "Komentar dan Hasil AI",
        "Baca komentar asli di sebelah hasil AI. Tanda bukti membantu menemukan hasil yang perlu diperiksa lagi.",
      ),
      filterForm,
      list,
      auditPagination(),
    );
  }

  function auditFilters() {
    const search = el("input", { id: "ai-audit-search", name: "search", type: "search", value: state.filters.search, placeholder: "Cari isi komentar atau akun" });
    const status = el("select", { id: "ai-audit-status", name: "status" }, [
      option("", "Semua status", state.filters.status),
      option("NOT_REQUESTED", "Belum dianalisis", state.filters.status),
      option("PENDING", "Menunggu atau berjalan", state.filters.status),
      option("COMPLETED", "Sudah dianalisis", state.filters.status),
      option("LEGACY", "Hasil lama—belum diperiksa", state.filters.status),
      option("REVIEW_REQUIRED", "Model cadangan—perlu dicek", state.filters.status),
      option("FAILED", "Analisis gagal", state.filters.status),
    ]);
    const verdict = el("select", { id: "ai-audit-verdict", name: "verdict" }, [
      option("", "Semua hasil", state.filters.verdict),
      option("complaint", "Dinilai sebagai keluhan", state.filters.verdict),
      option("not_complaint", "Dinilai bukan keluhan", state.filters.verdict),
      option("review", "Perlu diperiksa", state.filters.verdict),
      option("accurate", "Sudah ditandai tepat", state.filters.verdict),
      option("questionable", "Sudah ditandai meragukan", state.filters.verdict),
    ]);
    const form = el("form", { className: "audit-filter-bar" }, [
      el("div", { className: "field field-grow" }, [el("label", { htmlFor: "ai-audit-search", text: "Cari komentar" }), search]),
      el("div", { className: "field" }, [el("label", { htmlFor: "ai-audit-status", text: "Status analisis" }), status]),
      el("div", { className: "field" }, [el("label", { htmlFor: "ai-audit-verdict", text: "Hasil pemeriksaan" }), verdict]),
      el("div", { className: "button-row audit-filter-actions" }, [
        el("button", { className: "button button-primary", type: "submit", text: "Tampilkan" }),
        el("button", { className: "button button-secondary", type: "button", text: "Bersihkan", onClick: clearFilters }),
      ]),
    ]);
    form.addEventListener("submit", event => {
      event.preventDefault();
      state.filters.search = search.value.trim();
      state.filters.status = status.value;
      state.filters.verdict = verdict.value;
      state.filters.page = 1;
      loadAudit();
    });
    return form;
  }

  function option(value, text, selectedValue) {
    return el("option", { value, text, selected: String(value) === String(selectedValue) });
  }

  function clearFilters() {
    state.filters = { status: "", verdict: "", search: "", page: 1, per_page: PAGE_SIZE };
    loadAudit();
  }

  function auditCard(item) {
    const prediction = predictionOf(item);
    const status = item.analysis_status || item.status || (prediction ? "COMPLETED" : "NOT_REQUESTED");
    const grounding = prediction ? groundingState(item, prediction) : null;
    const source = item.source_account || item.account || "Sumber tidak diketahui";
    const timestamp = item.comment_created_at || item.timestamp || item.created_at;
    const postUrl = safeHttpUrl(item.post_url);

    return el("article", { className: "audit-card", dataset: { signalId: item.signal_id || item.id || "" } }, [
      el("header", { className: "audit-card-header" }, [
        el("div", {}, [
          el("strong", { text: source }),
          el("span", { text: formatDate(timestamp) }),
        ]),
        el("div", { className: "button-row" }, [
          badge(analysisStatusLabel(status), analysisStatusTone(status)),
          grounding ? groundingBadge(grounding) : null,
        ]),
      ]),
      el("div", { className: "audit-compare" }, [
        el("section", { className: "audit-original", ariaLabel: "Komentar asli" }, [
          el("span", { className: "audit-column-label", text: "Komentar asli" }),
          el("p", { className: "audit-comment-text", text: item.raw_text || item.comment_text || "Komentar tidak tersedia." }),
          postUrl ? el("a", { className: "safe-link small", href: postUrl, target: "_blank", rel: "noopener noreferrer", text: "Buka post sumber" }) : null,
        ]),
        el("section", { className: "audit-result", ariaLabel: resultColumnLabel(item, prediction) }, [
          el("span", { className: "audit-column-label", text: resultColumnLabel(item, prediction) }),
          prediction ? predictionResult(item, prediction, grounding) : pendingResult(status),
        ]),
      ]),
    ]);
  }

  function pendingResult(status) {
    const code = upper(status, "NOT_REQUESTED");
    const text = code === "FAILED"
      ? "AI belum berhasil membaca komentar ini. Komentar asli tetap aman dan dapat dicoba lagi."
      : code === "REVIEW_REQUIRED"
        ? "Model cadangan memberi petunjuk awal. Bandingkan lagi dengan komentar asli sebelum menganggapnya benar."
      : ["PENDING", "QUEUED", "RUNNING"].includes(code)
        ? "Komentar sedang menunggu atau dibaca oleh Sambat-AI."
        : "Komentar ini belum dianalisis. Aktifkan AI lalu tekan tombol analisis di bagian atas.";
    return el("div", { className: `audit-pending audit-pending-${code.toLowerCase()}` }, [el("p", { text })]);
  }

  function predictionResult(item, prediction, grounding) {
    const evidence = Array.isArray(prediction.evidence_spans) ? prediction.evidence_spans : [];
    const locations = Array.isArray(prediction.location_mentions) ? prediction.location_mentions : [];
    const feedback = selectedFeedback(item, prediction);
    const predictionId = prediction.id || item.prediction_id;
    return el("div", { className: "prediction-result" }, [
      el("div", { className: "prediction-verdict" }, [
        badge(prediction.is_complaint ? "Dinilai sebagai keluhan" : "Dinilai bukan keluhan", prediction.is_complaint ? "review" : ""),
        prediction.category ? badge(item.category_label || humanize(prediction.category)) : null,
        prediction.urgency ? badge(urgencyLabel(prediction.urgency), String(prediction.urgency).toLowerCase()) : null,
      ]),
      prediction.summary
        ? el("div", { className: "prediction-summary" }, [el("span", { text: "Ringkasan AI" }), el("p", { text: prediction.summary })])
        : null,
      evidence.length
        ? el("div", { className: "prediction-evidence" }, [
          el("span", { text: "Bukti yang dipakai AI" }),
          evidence.map(text => el("blockquote", { text })),
        ])
        : el("p", { className: "audit-warning", text: prediction.is_complaint ? "AI belum menunjukkan kutipan bukti." : "Tidak ada kutipan karena AI menilai ini bukan keluhan." }),
      locations.length
        ? el("p", { className: "prediction-location", text: `Lokasi yang dibaca: ${locations.map(item => item?.text || item).filter(Boolean).join(", ")}` })
        : el("p", { className: "prediction-location muted", text: "Lokasi tidak disebut atau belum cukup jelas." }),
      groundingPanel(grounding),
      providerDetails(item, prediction),
      predictionId ? feedbackControls(predictionId, feedback) : null,
    ]);
  }

  function groundingPanel(state) {
    return el("div", { className: `grounding-panel grounding-${state.key}` }, [
      el("div", {}, [groundingBadge(state), el("p", { text: state.explanation })]),
      state.issues.length
        ? el("ul", {}, state.issues.map(issue => el("li", { text: issue })))
        : null,
    ]);
  }

  function providerDetails(item, prediction) {
    const fallback = Boolean(prediction.fallback_used);
    const legacy = isLegacyPrediction(item, prediction);
    const failedAttempt = Array.isArray(item?.attempts)
      ? item.attempts.find(attempt => attempt?.error_type)
      : null;
    return el("details", { className: "provider-details" }, [
      el("summary", { text: legacy ? "Hasil dari sistem lama" : fallback ? "Model cadangan digunakan" : "Model utama digunakan" }),
      el("p", { text: legacy
        ? "Hasil ini berasal dari data dashboard lama. Gunakan sebagai referensi; ini bukan keluaran Sambat-AI saat ini."
        : fallback
          ? "Model utama sempat tidak siap, sehingga sistem memakai model cadangan. Hasil ini otomatis ditandai untuk dicek."
          : `Hasil dibuat oleh ${prediction.model_provider || "Ollama"} menggunakan ${prediction.model_id || "Sambat-AI"}.` }),
      failedAttempt
        ? el("p", { text: `Catatan percobaan: ${attemptFailureLabel(failedAttempt.error_type)} Hasil mentah tidak dipromosikan sebagai kesimpulan.` })
        : null,
    ]);
  }

  function attemptFailureLabel(errorType) {
    const value = String(errorType || "").toLowerCase();
    if (value.includes("schema") || value.includes("validation")) return "jawaban model tidak lolos pemeriksaan struktur atau bukti."
    if (value.includes("circuit")) return "model utama dilewati sementara setelah gangguan sambungan."
    if (value.includes("timeout")) return "model utama memerlukan waktu terlalu lama."
    return "model utama belum berhasil menyelesaikan analisis."
  }

  function feedbackControls(predictionId, current) {
    const accurate = el("button", {
      className: `button button-quiet feedback-button${current === "accurate" ? " active" : ""}`,
      type: "button",
      text: current === "accurate" ? "Tepat ✓" : "Tandai tepat",
      ariaPressed: current === "accurate",
    });
    const questionable = el("button", {
      className: `button button-quiet feedback-button${current === "questionable" ? " active questionable" : ""}`,
      type: "button",
      text: current === "questionable" ? "Meragukan ✓" : "Tandai meragukan",
      ariaPressed: current === "questionable",
    });
    accurate.addEventListener("click", () => saveFeedback(predictionId, "accurate", accurate));
    questionable.addEventListener("click", () => saveFeedback(predictionId, "questionable", questionable));
    return el("div", { className: "feedback-panel" }, [
      el("div", {}, [
        el("strong", { text: "Menurut Anda, apakah hasil AI tepat?" }),
        el("span", { text: "Tanda ini membantu memperbaiki sistem dan tidak mengubah komentar asli." }),
      ]),
      el("div", { className: "button-row" }, [accurate, questionable]),
    ]);
  }

  async function saveFeedback(predictionId, verdict, button) {
    await submitOnce(button, async () => {
      try {
        await api(`/api/system/analysis-audit/${encodeURIComponent(predictionId)}/feedback`, {
          method: "PUT",
          json: { verdict },
        });
        ctx.toast(verdict === "accurate" ? "Hasil ditandai tepat." : "Hasil ditandai meragukan untuk diperiksa lagi.");
        await loadAudit();
      } catch (error) {
        ctx.toast(error.message, true);
      }
    }, "Menyimpan…");
  }

  function auditPagination() {
    const page = count(state.audit.page) || 1;
    const pages = count(state.audit.pages) || 1;
    return el("div", { className: "pagination" }, [
      el("span", { text: `Halaman ${formatNumber(page)} dari ${formatNumber(pages)} · ${formatNumber(state.audit.total)} komentar` }),
      el("div", { className: "button-row" }, [
        el("button", { className: "button button-secondary", type: "button", text: "Sebelumnya", disabled: page <= 1, onClick: () => changePage(page - 1) }),
        el("button", { className: "button button-secondary", type: "button", text: "Selanjutnya", disabled: page >= pages, onClick: () => changePage(page + 1) }),
      ]),
    ]);
  }

  function changePage(page) {
    state.filters.page = page;
    loadAudit({ scroll: true });
  }

  function schedulePoll(delay = 7000) {
    window.clearTimeout(pollTimer);
    if (!disposed) pollTimer = window.setTimeout(pollProgress, delay);
  }

  async function pollProgress() {
    if (disposed || polling) return;
    polling = true;
    try {
      const [progressResult, aiResult] = await Promise.allSettled([
        api("/api/system/analysis-progress"),
        api("/api/system/ai-status"),
      ]);
      if (disposed) return;
      if (aiResult.status === "fulfilled") state.ai = aiResult.value;
      if (progressResult.status === "fulfilled") {
        state.progress = progressResult.value;
        const next = upper(state.progress?.status);
        if (FINAL_STATUSES.has(next) && next !== lastRunStatus) {
          await loadAudit();
          ctx.dataChanged("analysis");
          ctx.toast(next === "FAILED"
            ? "Proses selesai dengan kegagalan. Komentar asli tetap aman."
            : "Analisis selesai. Hasil pemeriksaan sudah diperbarui.", next === "FAILED");
        }
        lastRunStatus = next;
      }
      renderControl();
      renderProgress();
      updateHeader();
    } catch (_) {
      // Keep the latest useful information during a transient failure.
    } finally {
      polling = false;
      schedulePoll(isActive(state.progress?.status) ? 1200 : 7000);
    }
  }

  function updateHeader() {
    if (isActive(state.progress?.status)) ctx.setHeaderStatus("Sambat-AI sedang membaca komentar");
    else if (!state.ai?.available) ctx.setHeaderStatus("Sambat-AI belum tersambung");
    else ctx.setHeaderStatus(`AI ${state.ai?.ai_enabled ? "aktif" : "tidak aktif"} · ${formatNumber(auditCounts(state.audit).analyzed)} komentar dianalisis`);
  }

  await loadInitial();
  return dispose;
}
