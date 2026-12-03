import { caseMatching } from "../case-matching.js?v=20261202-24";
import { api, withQuery } from "../api.js";
import { assignmentBadge, openAssignmentForm, trackingCodePill } from "../assignments.js?v=20261202-24";
import {
  badge,
  clear,
  dataTable,
  detailValue,
  el,
  errorState,
  pageHeading,
  safeHttpUrl,
  surfaceHeader,
  tableEmpty,
} from "../dom.js";
import {
  formatDate,
  formatNumber,
  formatShortDate,
  humanize,
  normalizeUrgency,
  shortText,
  urgencyLabel,
} from "../format.js";

const SURABAYA_CENTER = [-7.2575, 112.7521];
const PAGE_SIZE = 20;
const PERIOD_LABELS = {
  all: "Semua Data",
  today: "Hari Ini",
  "7d": "7 Hari",
  "30d": "30 Hari",
  custom: "Tanggal Khusus",
};
const CHART_COLORS = ["#18755a", "#175cd3", "#e86516", "#9a6700", "#7f56d9", "#0891b2", "#b42318", "#667085"];
const URGENCY_COLORS = { critical: "#b42318", high: "#e86516", medium: "#d29b00", low: "#23855e" };

function number(value, fallback = 0) {
  if (value === null || value === undefined || value === "") return fallback;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function firstValue(...values) {
  return values.find(value => value !== undefined && value !== null && value !== "");
}

function distribution(value) {
  if (Array.isArray(value)) {
    return value.map(item => {
      if (Array.isArray(item)) return { key: String(item[0] || "Lainnya"), label: String(item[0] || "Lainnya"), count: number(item[1]) };
      return {
        ...(item && typeof item === "object" ? item : {}),
        key: String(firstValue(item?.key, item?.value, item?.label, item?.name, "Lainnya")),
        label: String(firstValue(item?.label, item?.name, item?.category, item?.urgency, item?.region, item?.key, "Lainnya")),
        count: number(firstValue(item?.count, item?.value, item?.total)),
      };
    });
  }
  if (value && typeof value === "object") {
    if (Array.isArray(value.labels) && Array.isArray(value.data)) {
      return value.labels.map((label, index) => ({ key: String(label), label: String(label), count: number(value.data[index]) }));
    }
    return Object.entries(value)
      .filter(([, count]) => Number.isFinite(Number(count)))
      .map(([label, count]) => ({ key: label, label, count: number(count) }));
  }
  return [];
}

function series(value) {
  if (Array.isArray(value)) return value;
  if (value && Array.isArray(value.items)) return value.items;
  if (value && Array.isArray(value.data) && Array.isArray(value.labels)) {
    return value.labels.map((label, index) => ({ date: label, count: value.data[index] }));
  }
  if (value && typeof value === "object") {
    return Object.entries(value).map(([date, count]) => ({ date, count }));
  }
  return [];
}

function issueIdentity(item) {
  return String(firstValue(item?.id, item?.prediction_id, item?.signal_id, item?.issue_id, ""));
}

function locationObject(item) {
  const candidate = item?.resolved_location || item?.location_resolution || item?.geospatial || {};
  const raw = item?.location;
  return {
    text: firstValue(
      typeof raw === "string" ? raw : raw?.display_name,
      raw?.normalized_text,
      raw?.raw_text,
      item?.location_text,
      item?.location_name,
      candidate?.display_name,
      candidate?.raw_location_text,
      candidate?.normalized_location_text,
      "Lokasi belum ditemukan",
    ),
    latitude: firstValue(item?.latitude, item?.lat, raw?.latitude, raw?.lat, candidate?.latitude, candidate?.lat),
    longitude: firstValue(item?.longitude, item?.lon, item?.lng, raw?.longitude, raw?.lon, raw?.lng, candidate?.longitude, candidate?.lon, candidate?.lng),
    confidence: firstValue(item?.location_confidence, raw?.confidence, candidate?.confidence),
    provider: firstValue(item?.location_provider, raw?.provider, candidate?.provider),
    status: firstValue(item?.location_status, raw?.status, candidate?.status),
  };
}

function evidenceText(item) {
  const value = firstValue(item?.evidence, item?.evidence_text, item?.supporting_comment, item?.evidence_span);
  if (typeof value === "string") return value;
  const spans = firstValue(item?.evidence_spans, item?.evidence_spans_json);
  if (Array.isArray(spans)) {
    return spans.map(span => typeof span === "string" ? span : firstValue(span?.text, span?.span, span?.evidence_span)).filter(Boolean).join("\n");
  }
  return "";
}

function normalizeIssue(raw = {}) {
  const location = locationObject(raw);
  return {
    ...raw,
    id: issueIdentity(raw),
    predictionId: firstValue(raw.prediction_id, raw.id),
    signalId: firstValue(raw.signal_id, raw.raw_signal_id),
    category: String(firstValue(raw.category_label, raw.category, raw.complaint_type, raw.type, "Belum dikategorikan")),
    urgency: normalizeUrgency(firstValue(raw.urgency, raw.priority, raw.priority_level)),
    summary: String(firstValue(raw.summary, raw.ai_summary, raw.description, "Ringkasan belum tersedia")),
    rawText: String(firstValue(raw.raw_text, raw.original_text, raw.comment, raw.text, "Komentar asli belum tersedia")),
    evidence: String(firstValue(evidenceText(raw), raw.raw_text, raw.original_text, "Bukti komentar belum tersedia")),
    sourceAccount: String(firstValue(raw.source_account, raw.account, raw.username, "Sumber tidak diketahui")),
    timestamp: firstValue(raw.timestamp, raw.comment_created_at, raw.created_at, raw.scraped_at),
    postUrl: firstValue(raw.post_url, raw.source_url, raw.url),
    location: String(location.text),
    latitude: number(location.latitude, NaN),
    longitude: number(location.longitude, NaN),
    locationConfidence: location.confidence,
    locationProvider: location.provider,
    locationStatus: location.status,
    region: String(firstValue(raw.region, raw.district, raw.kecamatan, raw.administrative_boundary, raw.location?.administrative_boundary, "Wilayah belum diketahui")),
    analysisQuality: String(firstValue(raw.analysis?.quality_state, raw.quality_state, "UNKNOWN")),
    groundingLabel: String(firstValue(raw.analysis?.grounding?.label, raw.grounding?.label, raw.grounding_label, "unknown")).toLowerCase(),
  };
}

function mergeIssues(...collections) {
  const index = new Map();
  for (const collection of collections) {
    for (const raw of Array.isArray(collection) ? collection : []) {
      const item = normalizeIssue(raw);
      const key = item.id || `${item.latitude}:${item.longitude}:${item.summary}`;
      index.set(key, normalizeIssue({ ...(index.get(key) || {}), ...raw }));
    }
  }
  return index;
}

function normalizePayload(raw = {}) {
  const table = raw.table || raw.problems_table || {};
  const map = raw.map || {};
  const charts = raw.charts || {};
  const items = firstValue(raw.items, raw.problems, raw.complaints, table.items, table.data, raw.data) || [];
  const mapItems = firstValue(raw.map_points, raw.points, raw.map_data, map.points, map.items) || [];
  const urgentItems = firstValue(raw.urgent_items, raw.urgent, raw.urgent_problems, raw.urgent_complaints) || [];
  const issueIndex = mergeIssues(items, mapItems, urgentItems);
  const getMerged = collection => collection.map(rawItem => issueIndex.get(issueIdentity(rawItem)) || normalizeIssue(rawItem));
  const summary = raw.metrics || raw.summary || raw.stats || {};
  const pagination = raw.pagination || table.pagination || {};
  const categories = distribution(firstValue(raw.categories, raw.category_distribution, charts.categories));
  const urgencies = distribution(firstValue(raw.urgencies, raw.urgency_distribution, charts.urgencies));
  const regions = distribution(firstValue(raw.regions, raw.region_distribution, charts.regions, raw.top_regions));
  const total = number(firstValue(summary.total, summary.total_problems, summary.total_complaints, raw.total, pagination.total));
  return {
    summary: {
      total,
      urgent: number(firstValue(summary.urgent, summary.urgent_count, summary.critical_high, summary.high_priority)),
      located: number(firstValue(summary.located, summary.located_count, summary.with_coordinates, summary.mapped)),
      analyzed: number(firstValue(summary.analyzed_comments, summary.analyzed, summary.analyzed_count, summary.completed_analysis, summary.predictions, total)),
      trusted: number(firstValue(summary.trusted_ai_problems, summary.trusted, 0)),
      legacy: number(firstValue(summary.legacy_unverified_problems, summary.legacy_unverified, 0)),
      fallback: number(firstValue(summary.fallback_review_problems, summary.fallback_review, 0)),
      outdated: number(firstValue(summary.outdated_ai_problems, summary.outdated, 0)),
      unlocated: number(firstValue(summary.unlocated, summary.unlocated_count, 0)),
      uniqueLocations: number(firstValue(summary.unique_locations, summary.unique_location_count, 0)),
      uniquePosts: number(firstValue(summary.unique_posts, summary.post_count, 0)),
      locationCoverage: number(firstValue(summary.location_coverage_percent, 0)),
    },
    categories,
    urgencies,
    regions,
    dailyTrend: series(firstValue(raw.daily_trend, raw.timeline, charts.daily_trend, charts.timeline)),
    acquisitionActivity: series(firstValue(raw.acquisition_activity, charts.acquisition_activity, charts.acquisition)),
    analysisActivity: series(firstValue(raw.analysis_activity, raw.analyzed_comments, charts.analysis_activity, charts.analyzed_comments)),
    items: getMerged(Array.isArray(items) ? items : []),
    mapPoints: getMerged(Array.isArray(mapItems) ? mapItems : []),
    urgentItems: getMerged(Array.isArray(urgentItems) ? urgentItems : []),
    pagination: {
      page: number(firstValue(pagination.page, table.page, raw.page), 1),
      pageSize: number(firstValue(pagination.page_size, pagination.per_page, table.page_size, raw.page_size), PAGE_SIZE),
      total: number(firstValue(pagination.total, table.total, raw.total), total),
      totalPages: Math.max(1, number(firstValue(pagination.total_pages, table.total_pages, table.pages, raw.total_pages), 1)),
    },
    filterOptions: raw.filter_options || raw.filters || {},
    availableQuality: raw.available_quality_counts || {},
    locationFunnel: raw.location_funnel || {},
    datasetRange: raw.dataset_range || {},
  };
}

function validCoordinate(issue) {
  const status = String(issue.locationStatus || "").toUpperCase();
  return (!status || status === "RESOLVED")
    && Number.isFinite(issue.latitude)
    && Number.isFinite(issue.longitude)
    && issue.latitude >= -90 && issue.latitude <= 90
    && issue.longitude >= -180 && issue.longitude <= 180;
}

function isCurrentAiIssue(issue) {
  return issue.analysisQuality === "SAHABAT_VALID";
}

function isStronglyGroundedIssue(issue) {
  return isCurrentAiIssue(issue) && issue.groundingLabel === "strong";
}

function analysisQualityMeta(value, groundingLabel = "unknown") {
  if (value === "SAHABAT_VALID") {
    const strong = groundingLabel === "strong";
    return {
      badge: strong ? "AI aktif · bukti kuat" : "AI aktif · perlu cek",
      detail: strong
        ? "AI versi aktif dengan dukungan teks kuat—belum diverifikasi manusia"
        : "AI versi aktif—dukungan teks perlu diperiksa dan belum diverifikasi manusia",
      heading: "Ringkasan AI versi aktif",
      tone: strong ? "running" : "review",
    };
  }
  if (value === "AI_OUTDATED") {
    return {
      badge: "AI versi sebelumnya",
      detail: "AI versi sebelumnya—perlu dianalisis ulang",
      heading: "Ringkasan AI versi sebelumnya",
      tone: "review",
    };
  }
  if (value === "HASIL_LAMA") {
    return {
      badge: "Hasil sistem lama",
      detail: "Hasil sistem lama—belum diperiksa ulang",
      heading: "Ringkasan hasil sistem lama",
      tone: "review",
    };
  }
  if (value === "FALLBACK_PERLU_DIPERIKSA") {
    return {
      badge: "Model cadangan",
      detail: "Model cadangan—perlu diperiksa",
      heading: "Ringkasan model cadangan",
      tone: "review",
    };
  }
  return {
    badge: "Belum terverifikasi",
    detail: "Status mutu analisis belum diketahui",
    heading: "Ringkasan yang perlu diperiksa",
    tone: "review",
  };
}

function formatDatasetDay(value) {
  if (!value) return "";
  const date = new Date(`${value}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat("id-ID", {
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(date);
}

function urgencyBadge(value) {
  const urgency = normalizeUrgency(value);
  return badge(urgencyLabel(urgency), urgency);
}

function chartRows(rows, key = "count") {
  return rows.map(row => number(firstValue(row?.[key], row?.count, row?.value, row?.total)));
}

const CATEGORY_ICONS = {
  // Jalan & transportasi — road with lane markings
  jalan: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19L8 5"/><path d="M16 5l4 14"/><path d="M12 6v2"/><path d="M12 11v2"/><path d="M12 16v2"/></svg>',
  // Infrastruktur — building/structure
  infrastruktur: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="3" width="16" height="18" rx="1"/><path d="M9 21V12h6v9"/><path d="M8 7h2"/><path d="M14 7h2"/><path d="M8 11h2"/><path d="M14 11h2"/></svg>',
  // Banjir & drainase — water waves
  banjir: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12c1.5-2 3.5-2 5 0s3.5 2 5 0 3.5-2 5 0 3.5 2 5 0"/><path d="M2 17c1.5-2 3.5-2 5 0s3.5 2 5 0 3.5-2 5 0 3.5 2 5 0"/><path d="M12 3v4"/><path d="M8 5v3"/><path d="M16 5v3"/></svg>',
  // Air & utilitas — water drop
  air: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2c0 0-7 8.5-7 13a7 7 0 0 0 14 0C19 10.5 12 2 12 2z"/><path d="M9.5 16a2.5 2.5 0 0 0 5 0"/></svg>',
  // Sampah & kebersihan — trash bin
  sampah: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></svg>',
  // Lingkungan — leaf/nature
  lingkungan: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M17 8C8 10 5.9 16.17 3.82 21.34"/><path d="M20.59 5.41a10 10 0 0 1-14.38 13.3"/><path d="M2 2c4.18 0 8.35 1.68 11.29 4.64"/></svg>',
  // Pipa — pipe/tube
  pipa: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 10h6v4H4z"/><path d="M14 10h6v4h-6z"/><path d="M10 12h4"/><path d="M7 6v4"/><path d="M7 14v4"/><path d="M17 6v4"/><path d="M17 14v4"/></svg>',
  // Layanan administrasi — document/clipboard
  administrasi: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="9" y1="13" x2="15" y2="13"/><line x1="9" y1="17" x2="13" y2="17"/></svg>',
  // Fasilitas umum — building/landmark
  fasilitas: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 21h18"/><path d="M5 21V7l7-4 7 4v14"/><path d="M9 21v-4h6v4"/><path d="M9 10h1"/><path d="M14 10h1"/><path d="M9 14h1"/><path d="M14 14h1"/></svg>',
  // Ketertiban & keamanan — shield
  ketertiban: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M9 12l2 2 4-4"/></svg>',
  keamanan: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M9 12l2 2 4-4"/></svg>',
  // Default — city/grid
  default: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="11" width="7" height="10" rx="1"/><rect x="14" y="3" width="7" height="18" rx="1"/><path d="M6 15h1"/><path d="M6 18h1"/><path d="M17 7h1"/><path d="M17 11h1"/><path d="M17 15h1"/></svg>',
};

function categoryIcon(label) {
  const value = label.toLowerCase();
  for (const [key, svg] of Object.entries(CATEGORY_ICONS)) {
    if (key !== "default" && value.includes(key)) return svg;
  }
  return CATEGORY_ICONS.default;
}

function categorySymbolNode(label) {
  const wrapper = document.createElement("span");
  wrapper.className = "category-symbol";
  wrapper.setAttribute("aria-hidden", "true");
  const parsed = new DOMParser().parseFromString(categoryIcon(label), "image/svg+xml").documentElement;
  wrapper.append(document.importNode(parsed, true));
  return wrapper;
}

function dateInput(id, label) {
  return el("div", { className: "field compact-field" }, [
    el("label", { htmlFor: id, text: label }),
    el("input", { id, type: "date" }),
  ]);
}

function localDateString(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function presetDateRange(period) {
  if (period === "all" || period === "custom") return { startDate: "", endDate: "" };
  const end = new Date();
  const start = new Date(end);
  if (period === "7d") start.setDate(start.getDate() - 6);
  else if (period === "30d") start.setDate(start.getDate() - 29);
  return { startDate: localDateString(start), endDate: localDateString(end) };
}

export async function mountAnalysis(ctx) {
  const state = {
    period: "all",
    startDate: "",
    endDate: "",
    category: "",
    urgency: "",
    quality: "all",
    search: "",
    page: 1,
    pageSize: PAGE_SIZE,
    mapMode: "markers",
  };
  const charts = new Map();
  let map = null;
  let markerLayer = null;
  let heatLayer = null;
  let latestPayload = null;
  let requestSequence = 0;
  let controller = null;
  let searchTimer = null;

  const root = el("div", { className: "section-stack" });
  const startDate = dateInput("analysis-start-date", "Mulai");
  const endDate = dateInput("analysis-end-date", "Sampai");
  const categorySelect = el("select", { id: "analysis-category" }, [el("option", { value: "", text: "Semua kategori" })]);
  const urgencySelect = el("select", { id: "analysis-urgency" }, [
    el("option", { value: "", text: "Semua urgensi" }),
    el("option", { value: "critical", text: "Kritis" }),
    el("option", { value: "high", text: "Tinggi" }),
    el("option", { value: "medium", text: "Sedang" }),
    el("option", { value: "low", text: "Rendah" }),
  ]);

  const searchInput = el("input", { id: "analysis-search", type: "search", placeholder: "Cari masalah, lokasi, atau akun sumber" });

  const presetButtons = Object.entries(PERIOD_LABELS)
    .filter(([key]) => key !== "custom")
    .map(([key, label]) => el("button", {
      className: `button button-secondary preset-button${key === state.period ? " active" : ""}`,
      type: "button",
      text: label,
      dataset: { period: key },
      onClick: () => {
        state.period = key;
        const range = presetDateRange(key);
        state.startDate = range.startDate;
        state.endDate = range.endDate;
        state.page = 1;
        startDate.querySelector("input").value = state.startDate;
        endDate.querySelector("input").value = state.endDate;
        updatePresetButtons();
        loadDashboard();
      },
    }));

  const applyCustom = el("button", {
    className: "button button-secondary",
    type: "button",
    text: "Terapkan tanggal",
    onClick: () => {
      const startValue = startDate.querySelector("input").value;
      const endValue = endDate.querySelector("input").value;
      if (!startValue || !endValue) {
        ctx.toast("Pilih tanggal mulai dan akhir terlebih dahulu.", true);
        return;
      }
      if (startValue > endValue) {
        ctx.toast("Tanggal mulai tidak boleh melewati tanggal akhir.", true);
        return;
      }
      state.period = "custom";
      state.startDate = startValue;
      state.endDate = endValue;
      state.page = 1;
      updatePresetButtons();
      loadDashboard();
    },
  });

  const resetFilters = el("button", {
    className: "button button-secondary",
    type: "button",
    text: "Reset filter",
    onClick: () => {
      Object.assign(state, { period: "all", startDate: "", endDate: "", category: "", urgency: "", quality: "all", search: "", page: 1 });
      startDate.querySelector("input").value = "";
      endDate.querySelector("input").value = "";
      categorySelect.value = "";
      urgencySelect.value = "";
      searchInput.value = "";
      updatePresetButtons();
      loadDashboard();
    },
  });

  const filterBar = el("section", { className: "surface filter-bar", ariaLabel: "Filter analisis" }, [
    el("div", { className: "filter-row" }, [
      el("span", { className: "filter-label", text: "Filter waktu" }),
      el("div", { className: "date-presets" }, presetButtons),
      el("details", { className: "custom-period" }, [
        el("summary", { text: "Tanggal khusus" }),
        el("div", { className: "custom-dates" }, [startDate, endDate, applyCustom]),
      ]),
    ]),
    el("div", { className: "filter-row analysis-fields" }, [
      el("div", { className: "field field-grow" }, [el("label", { htmlFor: "analysis-search", text: "Cari" }), searchInput]),
      el("div", { className: "field compact-field" }, [el("label", { htmlFor: "analysis-category", text: "Kategori" }), categorySelect]),
      el("div", { className: "field compact-field" }, [el("label", { htmlFor: "analysis-urgency", text: "Urgensi" }), urgencySelect]),
      resetFilters,
    ]),
  ]);

  const summaryMount = el("div", { className: "analysis-metrics" });
  const content = el("div", { id: "analysis-results", className: "section-stack" });
  root.append(pageHeading(
    "analysis",
    "Masalah Kota Surabaya",
    "Telusuri indikasi masalah dari komentar warga menurut kategori, urgensi, dan lokasi.",
  ), summaryMount, filterBar, content);
  ctx.mount.replaceChildren(root);

  function updatePresetButtons() {
    for (const button of presetButtons) {
      const active = button.dataset.period === state.period;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    }
  }

  categorySelect.addEventListener("change", () => {
    state.category = categorySelect.value;
    state.page = 1;
    loadDashboard();
  });
  urgencySelect.addEventListener("change", () => {
    state.urgency = urgencySelect.value;
    state.page = 1;
    loadDashboard();
  });

  searchInput.addEventListener("input", () => {
    window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(() => {
      state.search = searchInput.value.trim();
      state.page = 1;
      loadDashboard();
    }, 350);
  });

  function dashboardUrl() {
    return withQuery("/api/analytics/dashboard", {
      period: state.period,
      start_date: state.startDate,
      end_date: state.endDate,
      category: state.category,
      urgency: state.urgency,
      quality: state.quality,
      search: state.search,
      page: state.page,
      per_page: state.pageSize,
    });
  }

  async function loadDashboard({ quiet = false } = {}) {
    const sequence = ++requestSequence;
    controller?.abort();
    controller = new AbortController();
    if (!quiet) content.setAttribute("aria-busy", "true");
    try {
      const raw = await api(dashboardUrl(), { signal: controller.signal });
      if (sequence !== requestSequence) return;
      latestPayload = normalizePayload(raw || {});
      renderDashboard(latestPayload);
    } catch (error) {
      if (error?.name === "AbortError" || sequence !== requestSequence) return;
      if (!latestPayload) clear(content, errorState(error.message, () => loadDashboard()));
      else ctx.toast(error.message, true);
    } finally {
      if (sequence === requestSequence) content.removeAttribute("aria-busy");
    }
  }

  function syncCategoryOptions(payload) {
    const selected = state.category;
    const values = new Map(payload.categories.map(item => [item.key || item.label, item.label]));
    const provided = payload.filterOptions.categories;
    if (Array.isArray(provided)) {
      for (const item of provided) {
        const key = String(item?.key ?? item?.value ?? item?.label ?? item);
        const label = String(item?.label ?? item?.name ?? item);
        values.set(key, label);
      }
    }
    categorySelect.replaceChildren(el("option", { value: "", text: "Semua kategori" }));
    for (const [value, label] of [...values].sort((a, b) => a[1].localeCompare(b[1], "id"))) {
      categorySelect.append(el("option", { value, text: label, selected: value === selected }));
    }
    categorySelect.value = selected;
  }

  function renderDashboard(payload) {
    syncCategoryOptions(payload);
    destroyVisuals();
    const summary = renderSummary(payload);
    const datasetNotice = renderDatasetRangeNotice(payload);
    const activeCategory = renderActiveCategoryFilter(payload);
    const categoryOverview = renderCategoryOverview(payload);
    const overview = renderOverview(payload);
    const mapSection = renderMapSection(payload);
    const chartsSection = renderChartsSection();
    const tableSection = renderTable(payload);
    summaryMount.replaceChildren(summary);
    clear(content, datasetNotice, overview, activeCategory, categoryOverview, mapSection, tableSection, chartsSection);
    window.requestAnimationFrame(() => {
      initializeMap(payload);
      renderCharts(payload);
    });
  }

  function renderSummary(payload) {
    const cards = [
      [
        "Total Masalah",
        payload.summary.total,
        `${formatNumber(payload.summary.uniquePosts)} post induk terkait keluhan ini`,
        "",
      ],
      ["Mendesak", payload.summary.urgent, "Urgensi kritis dan tinggi", "urgent"],
      ["Lokasi ditemukan", payload.summary.located, `${formatNumber(payload.summary.uniqueLocations)} titik unik · cakupan ${formatNumber(payload.summary.locationCoverage)}%`, "located"],
      ["Komentar dianalisis", payload.summary.analyzed, "Total komentar warga yang telah diproses AI", "analyzed"],
    ];
    return el("section", { className: "summary-grid", ariaLabel: "Ringkasan masalah" }, cards.map(([label, value, hint, tone]) =>
      el("article", { className: "summary-card", dataset: { tone } }, [
        el("span", { text: label }),
        el("strong", { text: formatNumber(value) }),
        el("small", { text: hint }),
      ])));
  }



  function renderDatasetRangeNotice(payload) {
    const start = formatDatasetDay(payload.datasetRange.start_date);
    const end = formatDatasetDay(payload.datasetRange.end_date);
    if (!start || !end) return null;
    const emptyFilterHint = payload.summary.total === 0 && state.period !== "all"
      ? " Filter waktu yang dipilih tidak berisi data; coba Semua Data."
      : "";
    return el("section", { className: `dataset-range-notice${emptyFilterHint ? " dataset-empty" : ""}`, role: "note" }, [
      el("strong", { text: "Rentang data tersimpan" }),
      el("span", { text: `${start} sampai ${end}.${emptyFilterHint}` }),
    ]);
  }

  function renderActiveCategoryFilter(payload) {
    if (!state.category) return null;
    const category = payload.categories.find(item => (item.key || item.label) === state.category);
    const label = category?.label || state.category;
    return el("section", { className: "category-filter-status", role: "status" }, [
      el("div", {}, [
        el("strong", { text: `Filter kategori aktif: ${label}` }),
        el("span", { text: "Angka pada kartu kategori tetap menunjukkan perbandingan semua kategori pada filter waktu dan urgensi yang sama." }),
      ]),
      el("button", {
        className: "button button-secondary",
        type: "button",
        text: "Tampilkan semua kategori",
        onClick: () => {
          state.category = "";
          categorySelect.value = "";
          state.page = 1;
          loadDashboard();
        },
      }),
    ]);
  }

  function renderCategoryOverview(payload) {
    const categories = [...payload.categories].sort((a, b) => b.count - a.count).slice(0, 8);
    if (!categories.length) return null;
    return el("section", { className: "category-strip", ariaLabel: "Distribusi kategori" }, categories.map(item => {
      const active = state.category === (item.key || item.label);
      const oldReferences = number(item.legacy_count) + number(item.outdated_ai_count) + number(item.fallback_count);
      const helper = active
        ? "FILTER AKTIF · klik lagi untuk melepas"
        : `${formatNumber(item.all_count || item.count)} keluhan terdeteksi`;
      return el("button", {
        className: `category-card${active ? " active" : ""}`,
        type: "button",
        ariaPressed: active,
        onClick: () => {
          state.category = active ? "" : (item.key || item.label);
          categorySelect.value = state.category;
          state.page = 1;
          loadDashboard();
        },
      }, [
        categorySymbolNode(item.label),
        el("div", { className: "category-card-content" }, [
          el("span", { text: item.label }),
          el("strong", { text: formatNumber(item.count) }),
          el("small", { text: helper }),
        ]),
      ]);
    }));
  }

  function renderMapSection(payload) {
    const validPoints = payload.mapPoints.filter(validCoordinate);
    if (state.mapMode === "heat" && validPoints.length === 0) state.mapMode = "markers";
    const markerButton = el("button", {
      id: "map-marker-mode",
      className: `button button-quiet${state.mapMode === "markers" ? " active" : ""}`,
      type: "button",
      text: "Marker",
      ariaPressed: state.mapMode === "markers",
      onClick: () => setMapMode("markers"),
    });
    const heatButton = el("button", {
      id: "map-heat-mode",
      className: `button button-quiet${state.mapMode === "heat" ? " active" : ""}`,
      type: "button",
      text: "Heatmap",
      ariaPressed: state.mapMode === "heat",
      disabled: validPoints.length === 0,
      title: validPoints.length === 0 ? "Belum ada titik lokasi valid untuk heatmap" : "Tampilkan kepadatan seluruh titik lokasi valid pada filter aktif",
      onClick: () => setMapMode("heat"),
    });
    const mapCanvas = el("div", { id: "problem-map", className: "map-canvas", ariaLabel: "Peta persebaran masalah Surabaya" });
    const emptyMap = el("div", { id: "map-empty", className: "map-empty-overlay", hidden: true }, [
      el("div", {}, [
        el("strong", { text: "Belum ada lokasi presisi untuk filter ini" }),
        el("span", { text: "Masalah tanpa hasil geocoding yang cukup pasti tidak dipaksakan menjadi marker." }),
      ]),
    ]);
    const mapSurface = el("section", { className: "surface" }, [
      surfaceHeader(
        "Peta Persebaran Indikasi Masalah",
        `${formatNumber(payload.summary.located)} rekaman terpetakan menjadi ${formatNumber(payload.summary.uniqueLocations)} titik unik; ${formatNumber(payload.summary.unlocated)} rekaman belum memiliki lokasi yang cukup pasti.`,
        [markerButton, heatButton],
      ),
      el("div", { className: "map-coverage-note", role: "note" }, [
        el("strong", { text: `Cakupan lokasi ${formatNumber(payload.summary.locationCoverage)}%` }),
        el("span", { text: "Heatmap memakai seluruh titik lokasi valid pada filter aktif. Marker abu-abu dan hasil lama/cadangan tetap perlu diperiksa melalui komentar sumber." }),
      ]),
      mapCanvas,
      emptyMap,
      el("div", { className: "map-legend", ariaLabel: "Legenda urgensi" }, [
        legend("critical", "Kritis"), legend("high", "Tinggi"), legend("medium", "Sedang"), legend("low", "Rendah"),
        legend("unverified", "Perlu pemeriksaan"),
      ]),
    ]);
    return mapSurface;
  }

  function renderOverview(payload) {
    const urgentSurface = el("aside", { className: "surface urgent-panel", ariaLabel: "Daftar masalah mendesak" }, [
      surfaceHeader("Indikasi Mendesak", "Urgensi kritis dan tinggi pada filter aktif."),
      renderUrgentList(payload.urgentItems),
    ]);
    return el("section", { className: "analysis-overview", ariaLabel: "Tren dan indikasi mendesak" }, [
      chartCard("Tren Indikasi Harian", "Jumlah indikasi per hari pada periode yang dipilih.", "daily-trend-chart", "chart-wide"),
      urgentSurface,
    ]);
  }

  function legend(tone, label) {
    return el("span", { className: "legend-item" }, [
      el("span", { className: `legend-dot ${tone}`, "aria-hidden": "true" }),
      label,
    ]);
  }

  function renderUrgentList(items) {
    if (!items.length) return el("div", { className: "empty-state" }, [el("p", { text: "Tidak ada masalah mendesak pada filter ini." })]);
    return el("ul", { className: "urgent-list" }, items.map(issue => el("li", {}, [
      el("button", { className: "urgent-item", type: "button", onClick: () => openIssue(issue) }, [
        el("div", { className: "urgent-item-top" }, [el("strong", { text: issue.category }), urgencyBadge(issue.urgency)]),
        el("p", { text: shortText(issue.summary, 125) }),
        el("div", { className: "urgent-meta" }, [
          el("span", { text: issue.location }),
          el("span", { text: formatDate(issue.timestamp) }),
        ]),
      ]),
    ])));
  }

  function renderChartsSection() {
    return el("section", { className: "section-stack", ariaLabel: "Grafik analisis" }, [
      el("div", { className: "chart-grid" }, [
        chartCard("Distribusi Kategori", "Kategori masalah yang paling banyak muncul.", "category-chart"),
        chartCard("Distribusi Urgensi", "Perbandingan tingkat urgensi masalah.", "urgency-chart"),
        chartCard("Wilayah Terbanyak", "Wilayah yang paling sering disebut dan berhasil dikenali.", "region-chart"),
        chartCard("Aktivitas Pengambilan Data", "Post dan komentar yang dikumpulkan per hari.", "acquisition-chart"),
        chartCard("Komentar Dianalisis", "Jumlah komentar yang selesai dianalisis per hari.", "analysis-chart"),
      ]),
    ]);
  }

  function chartCard(title, subtitle, id, extra = "") {
    return el("article", { className: `surface chart-card ${extra}`.trim() }, [
      surfaceHeader(title, subtitle),
      el("div", { className: "chart-wrap" }, [el("canvas", { id, role: "img", ariaLabel: `${title}. ${subtitle}` })]),
    ]);
  }

  function assignmentAction(issue) {
    if (ctx.user?.role !== "ADMIN") return null;
    if (issue.assignment_unavailable) {
      return el("button", { type: "button", className: "button button-quiet", text: "Coba lagi", onClick: () => loadDashboard() });
    }
    if (issue.assignment) {
      return el("a", { className: "button button-quiet", text: "Lihat penugasan",
        href: `#assignments?tugas=${encodeURIComponent(issue.assignment.id)}` });
    }
    if (issue.assignment_ref) {
      return el("button", { type: "button", className: "button button-quiet", text: "Tugaskan", onClick: async () => {
        try { await openAssignmentForm(ctx, issue, () => loadDashboard({ quiet: true })); }
        catch (error) { ctx.toast(error.message, true); }
      } });
    }
    return null;
  }

  function renderTable(payload) {
    const body = el("tbody");
    if (!payload.items.length) body.append(tableEmpty(ctx.user?.role === "ADMIN" ? 7 : 6, "Tidak ada masalah yang cocok dengan filter."));
    else for (const issue of payload.items) {
      body.append(el("tr", {}, [
        el("td", {}, [el("strong", { className: "table-primary", text: formatDate(issue.timestamp) }), el("span", { className: "table-secondary", text: issue.sourceAccount })]),
        el("td", {}, [
          el("strong", { className: "table-primary", text: issue.category }),
          urgencyBadge(issue.urgency),
        ]),
        el("td", {}, [el("strong", { className: "table-primary", text: shortText(issue.summary, 170) }), el("span", { className: "table-secondary", text: shortText(issue.evidence, 120) }),
          issue.suspected_recurrence ? badge("Diduga muncul kembali", "review") : null]),
        el("td", {}, [el("strong", { className: "table-primary", text: issue.location }), el("span", { className: "table-secondary", text: issue.region })]),
        el("td", {}, [validCoordinate(issue) ? badge("Terpetakan", "done") : badge("Belum ditemukan")]),
        ctx.user?.role === "ADMIN" ? el("td", {}, issue.assignment ? [
          assignmentBadge(issue.assignment),
          trackingCodePill(issue.assignment),
          el("span", { className: "table-secondary", text: issue.assignment.assignee_name || "" }),
        ] : [badge(issue.assignment_unavailable || !issue.assignment_ref ? "Status belum tersedia" : "Belum ditugaskan")]) : null,
        el("td", { className: "table-actions" }, [el("button", { className: "button button-quiet", type: "button", text: "Lihat detail", onClick: () => openIssue(issue) }),
          assignmentAction(issue)]),
      ]));
    }
    const page = payload.pagination.page;
    const totalPages = payload.pagination.totalPages;
    const previous = el("button", {
      className: "button button-secondary",
      type: "button",
      text: "Sebelumnya",
      disabled: page <= 1,
      onClick: () => { state.page = Math.max(1, page - 1); loadDashboard(); scrollTable(); },
    });
    const next = el("button", {
      className: "button button-secondary",
      type: "button",
      text: "Selanjutnya",
      disabled: page >= totalPages,
      onClick: () => { state.page = Math.min(totalPages, page + 1); loadDashboard(); scrollTable(); },
    });
    return el("section", { id: "all-problems", className: "surface" }, [
      surfaceHeader("Seluruh Indikasi Masalah", "Tinjau bukti komentar dan tugaskan temuan yang perlu diperiksa."),
      dataTable(["Waktu & sumber", "Kategori & urgensi", "Ringkasan & bukti", "Lokasi", "Status lokasi",
        ...(ctx.user?.role === "ADMIN" ? ["Status penugasan"] : []), "Aksi"], body, "Seluruh Indikasi Masalah"),
      el("div", { className: "pagination" }, [
        el("span", { text: `Halaman ${formatNumber(page)} dari ${formatNumber(totalPages)} · ${formatNumber(payload.pagination.total)} masalah` }),
        el("div", { className: "button-row" }, [previous, next]),
      ]),
    ]);
  }

  function scrollTable() {
    window.setTimeout(() => document.getElementById("all-problems")?.scrollIntoView({ block: "start" }), 0);
  }



  function initializeMap(payload) {
    const L = window.L;
    const mapNode = document.getElementById("problem-map");
    const emptyNode = document.getElementById("map-empty");
    if (!L || !mapNode) return;
    const points = payload.mapPoints.filter(validCoordinate);
    mapNode.hidden = points.length === 0;
    emptyNode.hidden = points.length !== 0;
    if (!points.length) return;

    map = L.map(mapNode, { zoomControl: true }).setView(SURABAYA_CENTER, 11);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    }).addTo(map);

    markerLayer = typeof L.markerClusterGroup === "function"
      ? L.markerClusterGroup({
        showCoverageOnHover: false,
        maxClusterRadius: 48,
        iconCreateFunction: cluster => {
          const children = cluster.getAllChildMarkers();
          const rank = { critical: 0, high: 1, medium: 2, low: 3 };
          const urgency = children
            .map(child => normalizeUrgency(child.options.urgency))
            .sort((left, right) => rank[left] - rank[right])[0] || "medium";
          const count = cluster.getChildCount();
          const visual = el("span", { className: `urgency-cluster urgency-cluster-${urgency}` }, [
            el("strong", { text: count }),
            el("span", { className: "visually-hidden", text: `${count} masalah; urgensi tertinggi ${urgencyLabel(urgency)}` }),
          ]);
          return L.divIcon({ html: visual, className: "urgency-cluster-container", iconSize: [44, 44] });
        },
      })
      : L.layerGroup();
    const heatPoints = [];
    const bounds = [];
    for (const issue of points) {
      const urgency = normalizeUrgency(issue.urgency);
      const stronglyGrounded = isStronglyGroundedIssue(issue);
      const iconNode = el("span", {
        className: `issue-marker issue-marker-${urgency}${stronglyGrounded ? "" : " issue-marker-unverified"}`,
        "aria-hidden": "true",
      });
      const icon = L.divIcon({ html: iconNode, className: "issue-marker-container", iconSize: [27, 27], iconAnchor: [13, 27], popupAnchor: [0, -27] });
      const marker = L.marker([issue.latitude, issue.longitude], {
        icon,
        urgency,
        stronglyGrounded,
        title: `${issue.category} — ${urgencyLabel(urgency)} — ${analysisQualityMeta(issue.analysisQuality, issue.groundingLabel).badge}`,
      });
      marker.bindPopup(mapPopup(issue));
      markerLayer.addLayer(marker);
      const urgencyIntensity = ({ critical: 1, high: .82, medium: .58, low: .38 })[urgency];
      const evidenceWeight = stronglyGrounded ? 1 : .7;
      heatPoints.push([issue.latitude, issue.longitude, urgencyIntensity * evidenceWeight]);
      bounds.push([issue.latitude, issue.longitude]);
    }
    heatLayer = typeof L.heatLayer === "function" && heatPoints.length > 0
      ? L.heatLayer(heatPoints, { radius: 29, blur: 21, maxZoom: 16, minOpacity: .3 })
      : null;
    applyMapMode();
    if (bounds.length === 1) map.setView(bounds[0], 14);
    else map.fitBounds(bounds, { padding: [28, 28], maxZoom: 15 });
    window.setTimeout(() => map?.invalidateSize(), 60);
  }

  function mapPopup(issue) {
    const popup = el("div", { className: "map-popup" }, [
      el("strong", { text: issue.category }),
      urgencyBadge(issue.urgency),

      el("p", { text: `Lokasi: ${issue.location}` }),
      el("p", { text: shortText(issue.summary, 150) }),
      el("p", { text: `Waktu: ${formatDate(issue.timestamp)}` }),
      el("p", { text: `Bukti: ${shortText(issue.evidence, 150)}` }),
      el("button", { className: "button button-primary", type: "button", text: "Buka detail", onClick: () => openIssue(issue) }),
    ]);
    return popup;
  }

  function setMapMode(mode) {
    state.mapMode = mode;
    document.getElementById("map-marker-mode")?.classList.toggle("active", mode === "markers");
    document.getElementById("map-marker-mode")?.setAttribute("aria-pressed", String(mode === "markers"));
    document.getElementById("map-heat-mode")?.classList.toggle("active", mode === "heat");
    document.getElementById("map-heat-mode")?.setAttribute("aria-pressed", String(mode === "heat"));
    applyMapMode();
  }

  function applyMapMode() {
    if (!map) return;
    if (markerLayer && map.hasLayer(markerLayer)) map.removeLayer(markerLayer);
    if (heatLayer && map.hasLayer(heatLayer)) map.removeLayer(heatLayer);
    if (state.mapMode === "heat" && heatLayer) heatLayer.addTo(map);
    else markerLayer?.addTo(map);
  }

  function renderCharts(payload) {
    renderDailyChart(payload.dailyTrend);
    renderDistributionChart("category", "category-chart", payload.categories, false);
    renderDistributionChart("urgency", "urgency-chart", payload.urgencies.map(item => ({ ...item, normalized: normalizeUrgency(item.label) })), true);
    renderDistributionChart("region", "region-chart", payload.regions.slice(0, 10), false, "bar");
    renderActivityChart(payload.acquisitionActivity);
    renderAnalysisChart(payload.analysisActivity);
  }

  function chartColor(variable, defaultColor) {
    if (document.documentElement.dataset.theme !== "dark") return defaultColor;
    return getComputedStyle(document.documentElement).getPropertyValue(variable).trim();
  }

  function chartLabelColor() {
    return chartColor("--muted", window.Chart?.defaults.color ?? "#666");
  }

  function refreshChartTheme() {
    for (const chart of charts.values()) {
      chart.options.plugins.legend.labels.color = chartLabelColor();
      chart.update("none");
    }
  }

  function chartBase() {
    const grid = () => chartColor("--border", window.Chart.defaults.borderColor);
    return {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { position: "bottom", labels: { color: chartLabelColor(), usePointStyle: true, boxWidth: 9, padding: 15 } },
        tooltip: { displayColors: true },
      },
      scales: {
        x: { grid: { color: grid }, border: { color: grid }, ticks: { color: chartLabelColor } },
        y: { beginAtZero: true, grid: { color: grid }, border: { color: grid }, ticks: { color: chartLabelColor, precision: 0 } },
      },
    };
  }

  function createChart(key, canvasId, config, hasData) {
    const canvas = document.getElementById(canvasId);
    if (!canvas) return;
    const wrap = canvas.parentElement;
    wrap.querySelector(".chart-fallback")?.remove();
    if (!window.Chart || !hasData) {
      canvas.hidden = true;
      wrap.append(el("div", { className: "chart-fallback", text: window.Chart ? "Belum ada data untuk grafik ini." : "Pustaka grafik tidak dapat dimuat." }));
      return;
    }
    canvas.hidden = false;
    charts.get(key)?.destroy();
    charts.set(key, new window.Chart(canvas, config));
  }

  function renderDailyChart(rows) {
    const labels = rows.map(row => formatShortDate(firstValue(row.date, row.day, row.label)));
    const urgencyKeys = ["critical", "high", "medium", "low"];
    const hasUrgency = rows.some(row => urgencyKeys.some(key => row[key] !== undefined));
    const datasets = hasUrgency
      ? urgencyKeys.map(key => ({
        label: urgencyLabel(key),
        data: rows.map(row => number(row[key])),
        borderColor: URGENCY_COLORS[key],
        backgroundColor: `${URGENCY_COLORS[key]}22`,
        tension: .28,
        fill: false,
      }))
      : [{
        label: "Indikasi masalah",
        data: chartRows(rows),
        borderColor: CHART_COLORS[0],
        backgroundColor: "rgba(24,117,90,.12)",
        tension: .28,
        fill: true,
      }];
    createChart("daily", "daily-trend-chart", { type: "line", data: { labels, datasets }, options: chartBase() }, rows.length > 0);
  }

  function renderDistributionChart(key, canvasId, rows, urgency = false, type = "doughnut") {
    const labels = rows.map(row => urgency ? urgencyLabel(row.normalized) : row.label);
    const colors = urgency ? rows.map(row => URGENCY_COLORS[row.normalized]) : rows.map((_, index) => CHART_COLORS[index % CHART_COLORS.length]);
    const options = chartBase();
    if (type === "doughnut") delete options.scales;
    if (type === "bar") options.indexAxis = "y";
    createChart(key, canvasId, {
      type,
      data: { labels, datasets: [{ label: "Jumlah", data: rows.map(row => row.count), backgroundColor: colors, borderColor: () => chartColor("--surface", "#fff"), borderWidth: type === "doughnut" ? 2 : 0 }] },
      options,
    }, rows.some(row => row.count > 0));
  }

  function renderActivityChart(rows) {
    const labels = rows.map(row => formatShortDate(firstValue(row.date, row.day, row.label)));
    const hasSeparate = rows.some(row => row.posts !== undefined || row.comments !== undefined || row.runs !== undefined);
    const datasets = hasSeparate ? [
      { label: "Post", data: rows.map(row => number(row.posts)), backgroundColor: CHART_COLORS[1] },
      { label: "Komentar", data: rows.map(row => number(row.comments)), backgroundColor: CHART_COLORS[0] },
    ] : [{ label: "Aktivitas", data: chartRows(rows), backgroundColor: CHART_COLORS[0] }];
    createChart("acquisition", "acquisition-chart", { type: "bar", data: { labels, datasets }, options: chartBase() }, rows.length > 0);
  }

  function renderAnalysisChart(rows) {
    const labels = rows.map(row => formatShortDate(firstValue(row.date, row.day, row.label)));
    createChart("analysis", "analysis-chart", {
      type: "line",
      data: { labels, datasets: [{ label: "Komentar dianalisis", data: chartRows(rows), borderColor: CHART_COLORS[4], backgroundColor: "rgba(127,86,217,.12)", fill: true, tension: .28 }] },
      options: chartBase(),
    }, rows.length > 0);
  }

  function openIssue(issue) {
    const link = safeHttpUrl(issue.postUrl);
    const confidence = number(issue.locationConfidence, NaN);
    const quality = analysisQualityMeta(issue.analysisQuality, issue.groundingLabel);
    const body = [
      el("div", { className: "dialog-grid" }, [
        detailValue("Kategori", issue.category),
        detailValue("Urgensi", urgencyLabel(issue.urgency)),
        detailValue("Waktu & sumber", `${formatDate(issue.timestamp)} · ${issue.sourceAccount}`),
        detailValue("Lokasi", issue.location),
        detailValue("Wilayah", issue.region),
        detailValue("Kepastian lokasi", Number.isFinite(confidence) ? `${Math.round(confidence * (confidence <= 1 ? 100 : 1))}%${issue.locationProvider ? ` · ${humanize(issue.locationProvider)}` : ""}` : "Belum tersedia"),
        detailValue("Mutu analisis", quality.detail),
      ]),
      el("section", { className: "detail-block" }, [
        el("h3", { text: quality.heading }),
        el("p", { className: "detail-summary", text: issue.summary }),
      ]),
      el("section", { className: "detail-block" }, [
        el("h3", { text: "Potongan komentar pendukung" }),
        el("blockquote", { className: "evidence-quote", text: issue.evidence }),
      ]),
      el("section", { className: "detail-block" }, [
        el("h3", { text: "Komentar lengkap" }),
        el("blockquote", { className: "evidence-quote", text: issue.rawText }),
      ]),
    ];
    if (issue.assignment_ref && ctx.user) {
      body.push(caseMatching(ctx, issue, () => loadDashboard({ quiet: true })));
    }
    const actions = [];
    if (link) actions.push(el("a", { className: "button button-primary safe-link", href: link, target: "_blank", rel: "noopener noreferrer", text: "Buka postingan asli" }));
    ctx.openDialog({
      title: "Detail Masalah",
      description: "Hasil analisis adalah petunjuk. Cocokkan dengan bukti komentar sumber sebelum digunakan.",
      body,
      actions,
    });
  }

  function destroyVisuals() {
    for (const chart of charts.values()) chart.destroy();
    charts.clear();
    if (map) {
      map.remove();
      map = null;
      markerLayer = null;
      heatLayer = null;
    }
  }

  const onDataChanged = () => loadDashboard({ quiet: Boolean(latestPayload) });
  window.addEventListener("surabayasambat:data-changed", onDataChanged);
  window.addEventListener("surabayasambat:theme-changed", refreshChartTheme);
  updatePresetButtons();
  await loadDashboard();

  return () => {
    ++requestSequence;
    controller?.abort();
    window.clearTimeout(searchTimer);
    window.removeEventListener("surabayasambat:data-changed", onDataChanged);
    window.removeEventListener("surabayasambat:theme-changed", refreshChartTheme);
    destroyVisuals();
  };
}
