import { api, submitOnce, withQuery } from "../api.js";
import {
  badge,
  el,
  errorState,
  pageHeading,
  safeHttpUrl,
  surfaceHeader,
  tableEmpty,
} from "../dom.js";
import {
  formatDate,
  formatDuration,
  formatNumber,
  formatPercent,
  formatUsd,
  humanize,
  shortText,
  statusLabel,
  statusTone,
} from "../format.js?v=20260718-03";

const ACTIVE_STATUSES = new Set(["QUEUED", "RUNNING", "STOPPING", "PENDING"]);
const FINAL_STATUSES = new Set(["COMPLETED", "SUCCEEDED", "FAILED", "STOPPED", "CANCELLED", "PARTIAL"]);

function upper(value, fallback = "IDLE") {
  return String(value || fallback).toUpperCase();
}

function count(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

function isActive(value) {
  return ACTIVE_STATUSES.has(upper(value));
}

function asSources(value) {
  if (Array.isArray(value)) return value;
  return Array.isArray(value?.sources) ? value.sources : [];
}

function sourceKey(source) {
  return String(source?.source_key || source?.source_id || source?.id || "");
}

function runFromStatus(value) {
  return value?.run || null;
}

function progressPercent(value, fallbackProcessed = 0, fallbackTotal = 0) {
  const direct = Number(value);
  if (Number.isFinite(direct)) return Math.max(0, Math.min(100, direct));
  const processed = count(fallbackProcessed);
  const total = count(fallbackTotal);
  return total > 0 ? Math.max(0, Math.min(100, Math.round(processed / total * 100))) : 0;
}

function runBadge(status) {
  return badge(statusLabel(status), statusTone(status));
}

function relevanceLabel(value) {
  const code = String(value || "").trim().toLowerCase();
  return ({
    high: "Tinggi",
    medium: "Sedang",
    low: "Rendah",
    relevant: "Relevan",
    irrelevant: "Tidak relevan",
    pending: "Belum dinilai",
  })[code] || humanize(value, "Belum dinilai");
}

function acquisitionStageLabel(value) {
  const code = upper(value, "IDLE");
  return ({
    DISCOVERY: "Menemukan post",
    RELEVANCE_SCORING: "Menilai relevansi",
    POST_QUEUE: "Menyiapkan antrean post",
    COMMENT_SCRAPING: "Mengambil komentar",
    DEDUPLICATION: "Menghapus duplikat",
    PERSISTING: "Menyimpan data",
    ANALYSIS: "Menyiapkan analisis AI",
    REFRESH: "Memperbarui dashboard",
  })[code] || statusLabel(code);
}

function linkCell(text, url) {
  const safe = safeHttpUrl(url);
  if (!safe) return el("span", { text: text || "—" });
  return el("a", { href: safe, target: "_blank", rel: "noopener noreferrer", text: text || "Buka", className: "safe-link" });
}

export async function mountMonitoring(ctx) {
  const state = {
    acquisition: null,
    sources: [],
    usage: null,
    settings: null,
    runs: [],
    posts: [],
    postsTotal: 0,
    postsPage: 1,
    comments: [],
    commentsTotal: 0,
    commentsPage: 1,
  };
  let disposed = false;
  let polling = false;
  let pollTimer = null;
  let slowRefreshCounter = 0;
  let lastAcquisitionStatus = "IDLE";

  const dispose = () => {
    if (disposed) return;
    disposed = true;
    window.clearTimeout(pollTimer);
    window.removeEventListener("hashchange", stopWhenLeavingView);
  };
  const stopWhenLeavingView = () => {
    if (window.location.hash.replace(/^#/, "").split("?")[0] !== "monitoring") dispose();
  };
  window.addEventListener("hashchange", stopWhenLeavingView);

  const acquisitionMount = el("section", { className: "surface", id: "acquisition-control-section" });
  const acquisitionProgressMount = el("section", { className: "surface progress-card", id: "acquisition-progress-section" });
  const usageMount = el("section", { className: "surface", id: "usage-section" });
  const sourcesMount = el("section", { className: "surface", id: "sources-section" });
  const settingsMount = el("section", { className: "surface", id: "settings-section" });
  const historyMount = el("section", { className: "surface", id: "history-section" });
  const postsMount = el("section", { className: "surface", id: "posts-section" });
  const commentsMount = el("section", { className: "surface", id: "comments-section" });

  const root = el("div", { className: "section-stack" }, [
    pageHeading(
      "Monitoring Data",
      "Ambil dan Pantau Data",
      "Kelola akun sumber, ambil post dan komentar terbaru, lalu pantau proses dan penggunaan API.",
      [
        el("a", { className: "button button-secondary", href: "#ai-analysis", text: "Buka Analisis AI" }),
        el("a", { className: "button button-secondary", href: "#analysis", text: "Lihat Masalah Kota" }),
      ],
    ),
    acquisitionMount,
    acquisitionProgressMount,
    usageMount,
    el("div", { className: "monitor-grid" }, [sourcesMount, settingsMount]),
    historyMount,
    postsMount,
    commentsMount,
  ]);
  ctx.mount.replaceChildren(root);

  renderLoadingStates();

  function renderLoadingStates() {
    for (const [mount, title] of [
      [acquisitionMount, "Pengambilan Data"],
      [usageMount, "Penggunaan API dan Estimasi Biaya"],
      [sourcesMount, "Daftar Akun Sumber"],
      [settingsMount, "Monitoring Otomatis"],
      [historyMount, "Riwayat Pengambilan Data"],
      [postsMount, "Post Ditemukan"],
      [commentsMount, "Komentar Terkumpul"],
    ]) {
      mount.replaceChildren(surfaceHeader(title), el("div", { className: "loading-state" }, [el("p", { text: "Memuat…" })]));
    }
    acquisitionProgressMount.replaceChildren(surfaceHeader("Progress Pengambilan Data"), el("div", { className: "loading-state" }, [el("p", { text: "Memuat status…" })]));
  }

  async function loadInitial() {
    const requests = await Promise.allSettled([
      api("/api/acquisition/status"),
      api("/api/acquisition/sources"),
      api("/api/acquisition/usage"),
      api("/api/acquisition/monitoring-settings"),
      api("/api/acquisition/runs?page=1&per_page=15"),
      api("/api/acquisition/posts?page=1&per_page=20"),
      api("/api/acquisition/comments?page=1&per_page=20"),
    ]);
    if (disposed) return;
    const [acquisitionResult, sourcesResult, usageResult, settingsResult, runsResult, postsResult, commentsResult] = requests;
    applyResult(acquisitionResult, value => { state.acquisition = value; }, acquisitionMount, () => { renderAcquisitionControl(); renderAcquisitionProgress(); });
    applyResult(sourcesResult, value => { state.sources = asSources(value); }, sourcesMount, renderSources);
    applyResult(usageResult, value => { state.usage = value; }, usageMount, renderUsage);
    applyResult(settingsResult, value => { state.settings = value?.settings || value; }, settingsMount, renderSettings);
    applyResult(runsResult, value => { state.runs = value?.runs || []; }, historyMount, renderHistory);
    applyResult(postsResult, value => { state.posts = value?.posts || []; state.postsTotal = count(value?.total); state.postsPage = count(value?.page) || 1; }, postsMount, renderPosts);
    applyResult(commentsResult, value => { state.comments = value?.comments || []; state.commentsTotal = count(value?.total); state.commentsPage = count(value?.page) || 1; }, commentsMount, renderComments);
    if (state.acquisition) renderAcquisitionControl();
    lastAcquisitionStatus = upper(runFromStatus(state.acquisition)?.status);
    updateHeader();
    schedulePoll(1000);
  }

  function applyResult(result, apply, mount, render) {
    if (result.status === "fulfilled") {
      apply(result.value || {});
      render();
    } else {
      mount.replaceChildren(errorState(result.reason?.message || "Data belum tersedia.", loadInitial));
    }
  }

  function renderAcquisitionControl() {
    const status = state.acquisition || {};
    const running = Boolean(status.is_running) || isActive(status.run?.status);
    const run = status.run;
    const startButton = el("button", {
      className: "button button-primary",
      type: "button",
      text: "Ambil Data Terbaru",
      disabled: running || state.sources.length === 0,
      onClick: event => startAcquisition(event.currentTarget),
    });
    const stopButton = el("button", {
      className: "button button-danger",
      type: "button",
      text: "Hentikan Proses",
      disabled: !running,
      onClick: event => stopAcquisition(event.currentTarget),
    });
    acquisitionMount.replaceChildren(el("div", { className: "monitor-toolbar" }, [
      el("div", {}, [
        el("h2", { text: "Pengambilan Data Terbaru" }),
        el("p", { text: running
          ? `${status.message || run?.progress_message || "Proses sedang berjalan."} Data akan diperbarui otomatis.`
          : "Sistem menemukan post dari seluruh akun sumber, menilai relevansi, mengambil komentar, menghapus duplikat, lalu menyimpan hasilnya." }),
      ]),
      el("div", { className: "monitor-actions" }, [run ? runBadge(run.status) : badge("Siap"), startButton, stopButton]),
    ]));
  }

  async function startAcquisition(button) {
    await submitOnce(button, async () => {
      try {
        const result = await api("/api/acquisition/fetch-latest", { method: "POST" });
        state.acquisition = {
          is_running: true,
          progress_percent: 0,
          stage: result.status,
          message: "Proses dimasukkan ke antrean.",
          run: { id: result.run_id, status: result.status, current_stage: result.status },
        };
        lastAcquisitionStatus = upper(result.status);
        renderAcquisitionControl();
        renderAcquisitionProgress();
        ctx.toast("Pengambilan data terbaru dimulai.");
        schedulePoll(500);
      } catch (error) {
        ctx.toast(error.message, true);
      }
    }, "Memulai…");
  }

  async function stopAcquisition(button) {
    await submitOnce(button, async () => {
      try {
        const result = await api("/api/acquisition/stop", { method: "POST" });
        if (state.acquisition?.run) state.acquisition.run.status = result.status || "STOPPING";
        state.acquisition.is_running = true;
        state.acquisition.message = "Permintaan berhenti diterima. Menyelesaikan langkah yang aman…";
        renderAcquisitionControl();
        renderAcquisitionProgress();
        ctx.toast("Sistem sedang menghentikan proses dengan aman.");
      } catch (error) {
        ctx.toast(error.message, true);
      }
    }, "Menghentikan…");
  }

  function progressStat(label, value) {
    const display = typeof value === "string" && value.includes("/") ? value : formatNumber(value);
    return el("div", { className: "progress-stat" }, [el("span", { text: label }), el("strong", { text: display })]);
  }

  function renderAcquisitionProgress() {
    const status = state.acquisition || {};
    const run = status.run || {};
    const percentage = progressPercent(status.progress_percent, run.queue_processed, run.queue_total);
    const message = status.message || run.progress_message || (run.id ? "Menunggu pembaruan proses." : "Belum ada proses pengambilan data.");
    acquisitionProgressMount.replaceChildren(
      surfaceHeader("Progress Pengambilan Data", run.id ? `Run ${run.id}` : "Status proses terakhir"),
      el("div", { className: "progress-main" }, [
        el("div", { className: "progress-heading" }, [
          el("strong", {}, [isActive(run.status) ? el("span", { className: "busy-dot", "aria-hidden": "true" }) : null, acquisitionStageLabel(status.stage || run.current_stage || run.status)]),
          el("span", { text: formatPercent(percentage) }),
        ]),
        el("progress", { className: "progress-bar", max: 100, value: percentage, ariaLabel: `Progress ${formatPercent(percentage)}` }),
        el("p", { className: "section-subtitle", text: message }),
      ]),
      el("div", { className: "progress-stats" }, [
        progressStat("Akun diproses", `${count(run.source_processed)}/${count(run.source_total)}`),
        progressStat("Post dalam antrean", `${count(run.queue_processed)}/${count(run.queue_total)}`),
        progressStat("Post ditemukan", run.discovered_count),
        progressStat("Komentar", run.comment_count),
        progressStat("Data baru", run.inserted_count),
        progressStat("Gagal", run.failed_count),
      ]),
    );
  }

  function renderUsage() {
    const usage = state.usage || {};
    usageMount.replaceChildren(
      surfaceHeader("Penggunaan API dan Estimasi Biaya", "Biaya dihitung dari panggilan eksternal yang tercatat, bukan perkiraan dekoratif."),
      el("div", { className: "usage-grid" }, [
        usageStat("Panggilan hari ini", usage.today_calls),
        usageStat("Biaya hari ini", formatUsd(usage.today_cost), true),
        usageStat("Panggilan minggu ini", usage.week_calls),
        usageStat("Total estimasi biaya", formatUsd(usage.total_cost), true),
      ]),
      el("div", { className: "usage-detail", text: `${formatNumber(usage.billable_successes)} panggilan berhasil dan dapat ditagihkan · ${formatNumber(usage.tokens_available)} dari ${formatNumber(usage.tokens_total)} token tersedia · ${tokenStatusText(usage.token_status)}` }),
    );
  }

  function usageStat(label, value, formatted = false) {
    return el("div", { className: "usage-stat" }, [el("span", { text: label }), el("strong", { text: formatted ? value : formatNumber(value) })]);
  }

  function tokenStatusText(value) {
    if (!Array.isArray(value) || !value.length) return "Status token belum tersedia";
    const active = value.filter(item => String(item?.status || "").toLowerCase() === "active").length;
    const exhausted = value.filter(item => String(item?.status || "").toLowerCase() === "exhausted").length;
    return `${formatNumber(active)} token aktif${exhausted ? ` · ${formatNumber(exhausted)} token habis` : ""}`;
  }

  function renderSources() {
    const urlInput = el("input", { id: "source-profile-url", name: "profile_url", type: "text", required: true, placeholder: "https://www.instagram.com/username/ atau @username" });
    const priority = el("select", { id: "source-priority", name: "priority_level" }, [
      el("option", { value: 1, text: "Prioritas tinggi" }),
      el("option", { value: 2, text: "Prioritas sedang" }),
      el("option", { value: 3, text: "Prioritas normal", selected: true }),
    ]);
    const submit = el("button", { className: "button button-primary", type: "submit", text: "Tambah sumber" });
    const form = el("form", { className: "source-form" }, [
      el("div", { className: "field" }, [el("label", { htmlFor: "source-profile-url", text: "URL profil akun sumber" }), urlInput]),
      el("div", { className: "field" }, [el("label", { htmlFor: "source-priority", text: "Prioritas" }), priority]),
      submit,
    ]);
    form.addEventListener("submit", event => {
      event.preventDefault();
      addSource(form, submit);
    });
    const list = el("ul", { className: "source-list" });
    if (!state.sources.length) list.append(el("li", {}, [el("div", { className: "empty-state" }, [el("p", { text: "Belum ada akun sumber. Tambahkan profil agar sistem dapat menemukan post secara otomatis." })])]));
    else for (const source of state.sources) {
      const key = sourceKey(source);
      list.append(el("li", {}, [el("div", { className: "source-row" }, [
        el("div", {}, [
          el("strong", { text: source.source_account || source.source_key || "Akun sumber" }),
          el("span", { text: `${humanize(source.platform, "Instagram")} · Prioritas ${source.priority_level || 3} · ${source.is_active === false || source.status === "inactive" ? "Tidak aktif" : "Aktif"}` }),
        ]),
        el("button", { className: "button button-danger button-quiet", type: "button", text: "Hapus", disabled: !key, onClick: () => confirmDeleteSource(source) }),
      ])]));
    }
    sourcesMount.replaceChildren(surfaceHeader("Daftar Akun Sumber", `${formatNumber(state.sources.length)} akun terdaftar`), form, list);
  }

  async function addSource(form, button) {
    await submitOnce(button, async () => {
      const data = new FormData(form);
      try {
        const result = await api("/api/acquisition/sources", {
          method: "POST",
          json: { profile_url: data.get("profile_url"), priority_level: Number(data.get("priority_level")) },
        });
        if (result?.source) state.sources.push(result.source);
        else await refreshSources();
        renderSources();
        renderAcquisitionControl();
        ctx.toast("Akun sumber ditambahkan.");
      } catch (error) {
        ctx.toast(error.message, true);
      }
    }, "Menambahkan…");
  }

  function confirmDeleteSource(source) {
    ctx.confirm({
      title: "Hapus akun sumber?",
      message: `${source.source_account || source.source_key} tidak lagi dipantau. Data yang sudah dikumpulkan tetap tersimpan.`,
      confirmLabel: "Hapus sumber",
      danger: true,
      onConfirm: async button => {
        await submitOnce(button, async () => {
          try {
            await api(`/api/acquisition/sources/${encodeURIComponent(sourceKey(source))}`, { method: "DELETE" });
            state.sources = state.sources.filter(item => sourceKey(item) !== sourceKey(source));
            ctx.closeDialog();
            renderSources();
            renderAcquisitionControl();
            ctx.toast("Akun sumber dihapus.");
          } catch (error) {
            ctx.toast(error.message, true);
          }
        }, "Menghapus…");
      },
    });
  }

  async function refreshSources() {
    state.sources = asSources(await api("/api/acquisition/sources"));
  }

  function renderSettings() {
    const settings = state.settings || {};
    const enabled = el("input", { id: "monitoring-enabled", name: "monitoring_enabled", type: "checkbox", checked: Boolean(settings.monitoring_enabled) });
    const interval = el("input", { id: "monitoring-interval", name: "monitoring_interval_minutes", type: "number", min: 5, max: 10080, value: count(settings.monitoring_interval_minutes) || 120 });
    const maxPosts = el("input", { id: "monitoring-max-posts", name: "max_posts_per_source", type: "number", min: 1, max: 100, value: count(settings.max_posts_per_source) || 10 });
    const comments = el("input", { id: "monitoring-comments", name: "comments_per_post", type: "number", min: 1, max: 1000, value: count(settings.comments_per_post) || 100 });
    const submit = el("button", { className: "button button-primary", type: "submit", text: "Simpan pengaturan" });
    const form = el("form", { className: "settings-form" }, [
      el("label", { className: "setting-toggle wide", htmlFor: "monitoring-enabled" }, [enabled, el("span", { text: "Aktifkan pengambilan data otomatis" })]),
      fieldControl("monitoring-interval", "Interval (menit)", interval),
      fieldControl("monitoring-max-posts", "Maks. post per akun", maxPosts),
      fieldControl("monitoring-comments", "Komentar per post", comments),
      el("div", { className: "wide button-row" }, [submit]),
    ]);
    form.addEventListener("submit", event => {
      event.preventDefault();
      saveSettings(form, submit);
    });
    settingsMount.replaceChildren(surfaceHeader("Monitoring Otomatis", settings.updated_at ? `Terakhir disimpan ${formatDate(settings.updated_at)}` : "Pengaturan tersimpan di database"), form);
  }

  function fieldControl(id, label, control) {
    return el("div", { className: "field" }, [el("label", { htmlFor: id, text: label }), control]);
  }

  async function saveSettings(form, button) {
    await submitOnce(button, async () => {
      const data = new FormData(form);
      try {
        const result = await api("/api/acquisition/monitoring-settings", {
          method: "PUT",
          json: {
            monitoring_enabled: data.get("monitoring_enabled") === "on",
            monitoring_interval_minutes: Number(data.get("monitoring_interval_minutes")),
            max_posts_per_source: Number(data.get("max_posts_per_source")),
            comments_per_post: Number(data.get("comments_per_post")),
          },
        });
        state.settings = result.settings || result;
        renderSettings();
        ctx.toast("Pengaturan monitoring otomatis disimpan.");
      } catch (error) {
        ctx.toast(error.message, true);
      }
    }, "Menyimpan…");
  }

  function renderHistory() {
    const body = el("tbody");
    if (!state.runs.length) body.append(tableEmpty(7, "Belum ada riwayat pengambilan data."));
    else for (const run of state.runs) body.append(el("tr", {}, [
      el("td", {}, [el("strong", { className: "table-primary", text: formatDate(run.started_at) }), el("span", { className: "table-secondary", text: run.id || "—" })]),
      el("td", {}, [el("span", { text: humanize(run.trigger, "Manual") })]),
      el("td", {}, [runBadge(run.status)]),
      el("td", { text: formatNumber(run.discovered_count) }),
      el("td", { text: formatNumber(run.comment_count) }),
      el("td", {}, [el("strong", { text: formatNumber(run.external_request_count) }), el("span", { className: "table-secondary", text: formatUsd(run.estimated_cost) })]),
      el("td", { text: formatDuration(run.started_at, run.finished_at) }),
    ]));
    historyMount.replaceChildren(
      surfaceHeader("Riwayat Pengambilan Data", "Status, hasil, pemakaian API, biaya, dan durasi setiap sesi."),
      el("div", { className: "table-wrap" }, [el("table", { className: "data-table" }, [
        el("thead", {}, [el("tr", {}, ["Waktu & run", "Pemicu", "Status", "Post", "Komentar", "API & biaya", "Durasi"].map(label => el("th", { text: label })))]),
        body,
      ])]),
    );
  }

  function renderPosts() {
    const body = el("tbody");
    if (!state.posts.length) body.append(tableEmpty(6, "Belum ada post. Klik Ambil Data Terbaru untuk memulai discovery."));
    else for (const post of state.posts) body.append(el("tr", {}, [
      el("td", {}, [linkCell(post.post_shortcode || `Post ${post.id}`, post.post_url), el("span", { className: "table-secondary", text: (post.source_keys || []).join(", ") || humanize(post.platform) })]),
      el("td", {}, [el("strong", { className: "table-primary", text: shortText(post.caption, 130) || "Tanpa caption" })]),
      el("td", {}, [badge(relevanceLabel(post.relevance_label), post.relevance_label === "relevant" ? "done" : "")]),
      el("td", { text: formatNumber(post.relevance_score) }),
      el("td", { text: formatNumber(post.comment_count) }),
      el("td", { text: formatDate(post.discovered_at) }),
    ]));
    const pages = Math.max(1, Math.ceil(state.postsTotal / 20));
    postsMount.replaceChildren(
      surfaceHeader("Post Ditemukan", `${formatNumber(state.postsTotal)} post tersimpan setelah discovery dan relevance scoring.`),
      el("div", { className: "table-wrap" }, [el("table", { className: "data-table" }, [
        el("thead", {}, [el("tr", {}, ["Post & sumber", "Caption", "Relevansi", "Skor", "Komentar", "Ditemukan"].map(label => el("th", { text: label })))]), body,
      ])]),
      tablePagination("posts", state.postsPage, pages, state.postsTotal),
    );
  }

  function renderComments() {
    const body = el("tbody");
    if (!state.comments.length) body.append(tableEmpty(6, "Belum ada komentar yang dikumpulkan."));
    else for (const comment of state.comments) body.append(el("tr", {}, [
      el("td", {}, [el("strong", { className: "table-primary", text: comment.source_account || "Sumber tidak diketahui" }), linkCell("Buka post", comment.post_url)]),
      el("td", {}, [el("span", { className: "table-primary", text: shortText(comment.raw_text, 190) })]),
      el("td", {}, [badge(statusLabel(comment.analysis_status), comment.analysis_status === "COMPLETED" ? "done" : "")]),
      el("td", { text: comment.is_baseline ? "Data lama" : "Data baru" }),
      el("td", { text: formatDate(comment.comment_created_at) }),
      el("td", { text: formatDate(comment.scraped_at) }),
    ]));
    const pages = Math.max(1, Math.ceil(state.commentsTotal / 20));
    commentsMount.replaceChildren(
      surfaceHeader("Komentar Terkumpul", `${formatNumber(state.commentsTotal)} komentar tersimpan setelah deduplikasi.`),
      el("div", { className: "table-wrap" }, [el("table", { className: "data-table" }, [
        el("thead", {}, [el("tr", {}, ["Akun & post", "Komentar", "Status AI", "Jenis data", "Waktu komentar", "Diambil"].map(label => el("th", { text: label })))]), body,
      ])]),
      tablePagination("comments", state.commentsPage, pages, state.commentsTotal),
    );
  }

  function tablePagination(kind, page, pages, total) {
    const previous = el("button", { className: "button button-secondary", type: "button", text: "Sebelumnya", disabled: page <= 1, onClick: () => loadTablePage(kind, page - 1) });
    const next = el("button", { className: "button button-secondary", type: "button", text: "Selanjutnya", disabled: page >= pages, onClick: () => loadTablePage(kind, page + 1) });
    return el("div", { className: "pagination" }, [
      el("span", { text: `Halaman ${formatNumber(page)} dari ${formatNumber(pages)} · ${formatNumber(total)} data` }),
      el("div", { className: "button-row" }, [previous, next]),
    ]);
  }

  async function loadTablePage(kind, page) {
    const mount = kind === "posts" ? postsMount : commentsMount;
    mount.setAttribute("aria-busy", "true");
    try {
      const result = await api(withQuery(`/api/acquisition/${kind}`, { page, per_page: 20 }));
      if (kind === "posts") {
        state.posts = result.posts || [];
        state.postsTotal = count(result.total);
        state.postsPage = count(result.page) || page;
        renderPosts();
      } else {
        state.comments = result.comments || [];
        state.commentsTotal = count(result.total);
        state.commentsPage = count(result.page) || page;
        renderComments();
      }
      mount.scrollIntoView({ block: "start" });
    } catch (error) {
      ctx.toast(error.message, true);
    } finally {
      mount.removeAttribute("aria-busy");
    }
  }

  function schedulePoll(delay = 4000) {
    window.clearTimeout(pollTimer);
    if (!disposed) pollTimer = window.setTimeout(pollStatus, delay);
  }

  async function pollStatus() {
    if (disposed || polling) return;
    polling = true;
    try {
      const [acquisitionResult] = await Promise.allSettled([
        api("/api/acquisition/status"),
      ]);
      if (disposed) return;
      if (acquisitionResult.status === "fulfilled") {
        state.acquisition = acquisitionResult.value;
        renderAcquisitionControl();
        renderAcquisitionProgress();
        const next = upper(runFromStatus(state.acquisition)?.status);
        if (FINAL_STATUSES.has(next) && next !== lastAcquisitionStatus) await acquisitionFinished(next);
        lastAcquisitionStatus = next;
      }
      updateHeader();

      slowRefreshCounter += 1;
      if (slowRefreshCounter >= 4) {
        slowRefreshCounter = 0;
        await refreshUsageAndHistory();
      }
    } catch (_) {
      // A transient polling failure must not replace the last useful state.
    } finally {
      polling = false;
      const active = isActive(runFromStatus(state.acquisition)?.status);
      schedulePoll(active ? 1600 : 8000);
    }
  }

  async function acquisitionFinished(status) {
    if (status === "FAILED") ctx.toast("Pengambilan data selesai dengan kegagalan. Lihat riwayat untuk rinciannya.", true);
    else ctx.toast(status === "STOPPED" ? "Pengambilan data dihentikan dengan aman." : "Pengambilan data selesai. Dashboard analisis diperbarui.");
    await refreshAfterRun();
    ctx.dataChanged("acquisition");
  }

  async function refreshAfterRun() {
    await Promise.allSettled([refreshSources(), refreshUsageAndHistory(), refreshPosts(), refreshComments()]);
    renderSources();
    renderAcquisitionControl();
  }

  async function refreshUsageAndHistory() {
    const [usage, runs] = await Promise.allSettled([
      api("/api/acquisition/usage"),
      api("/api/acquisition/runs?page=1&per_page=15"),
    ]);
    if (usage.status === "fulfilled") {
      state.usage = usage.value;
      renderUsage();
    }
    if (runs.status === "fulfilled") {
      state.runs = runs.value.runs || [];
      renderHistory();
    }
  }

  async function refreshPosts() {
    const result = await api("/api/acquisition/posts?page=1&per_page=20");
    state.posts = result.posts || [];
    state.postsTotal = count(result.total);
    state.postsPage = count(result.page) || 1;
    renderPosts();
  }

  async function refreshComments() {
    const result = await api("/api/acquisition/comments?page=1&per_page=20");
    state.comments = result.comments || [];
    state.commentsTotal = count(result.total);
    state.commentsPage = count(result.page) || 1;
    renderComments();
  }

  function updateHeader() {
    const acquisitionRunning = isActive(runFromStatus(state.acquisition)?.status);
    if (acquisitionRunning) ctx.setHeaderStatus("Pengambilan data sedang berjalan");
    else ctx.setHeaderStatus(`${formatNumber(state.sources.length)} sumber dipantau`);
  }

  await loadInitial();

  return dispose;
}
