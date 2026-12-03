import { api, withQuery } from "./api.js";
import { assignmentActions, taskPanel } from "./assignment-progress.js?v=20261202-24";
import { assignmentBadge, assignmentKind } from "./assignments.js?v=20261202-24";
import { badge, el, field } from "./dom.js";
import { formatDate, formatNumber } from "./format.js";

const queues = {
  all: "Semua tugas",
  active: "Aktif",
  late: "Lewat tenggat",
  review: "Menunggu tinjauan",
  archive: "Arsip",
};

const actionLabels = {
  PROGRESS: "Progres dicatat",
  BLOCK: "Hambatan dilaporkan",
  UNBLOCK: "Hambatan teratasi",
};
const timeLabel = value => value ? `${formatDate(value)} WIB` : "Tenggat belum ditentukan";
const isOpen = task => ["ASSIGNED", "IN_PROGRESS"].includes(task.status);

function action(text, onClick, kind = "secondary") {
  return el("button", { type: "button", className: `button button-${kind}`, text, onClick });
}

function mapsLink(task) {
  const location = task.match_location;
  const point = location?.status === "RESOLVED" && Number.isFinite(location.latitude) && Number.isFinite(location.longitude);
  const query = point ? `${location.latitude},${location.longitude}` : task.location_hint?.trim();
  if (!query) return null;
  const url = new URL("https://www.google.com/maps/search/");
  url.searchParams.set("api", "1");
  url.searchParams.set("query", point || /surabaya/i.test(query) ? query : `${query}, Surabaya`);
  return el("a", { className: "button button-quiet", href: url.href, target: "_blank", rel: "noopener noreferrer", text: "Buka peta" });
}

export async function showOfficerWorkspace({ user, title, content }) {
  title.textContent = "Tugas Saya";
  content.querySelector(".staff-heading h1").after(el("p", { className: "officer-identity", text: user.name }));
  const view = el("div", { className: "officer-workspace" });
  const stats = el("div", { className: "officer-metrics", ariaLabel: "Ringkasan penugasan" });
  const toolbar = el("div", { className: "officer-toolbar" });
  const next = el("aside", { className: "officer-next surface", ariaLabel: "Tenggat terdekat" });
  const detail = el("div", { className: "officer-focused" });
  const body = el("div", { className: "officer-results" });
  const notice = el("p", { className: "officer-result-status", role: "status" });
  const paging = el("div", { className: "staff-toolbar officer-paging" });
  const search = field({ id: "officer-search", label: "Cari tugas", type: "search", placeholder: "Judul, lokasi, atau kategori" });
  search.querySelector("input").maxLength = 120;
  const filter = field({ id: "officer-queue", label: "Status", options: Object.entries(queues).map(([value, label]) => ({ value, label })),
    value: "all" });
  const filterSelect = filter.querySelector("select");
  const filters = el("form", { className: "officer-filters" }, [
    search, filter, el("button", { className: "button button-secondary", type: "submit", text: "Cari" }),
  ]);
  const listHeading = el("h2", { className: "officer-list-title", text: "Daftar tugas" });
  const tabs = el("nav", { className: "officer-tabs", ariaLabel: "Tampilan tugas petugas" });
  const board = el("section", { className: "officer-board surface", "aria-labelledby": "officer-list-heading" }, [
    listHeading, filters, notice, body, paging,
  ]);
  listHeading.id = "officer-list-heading";
  toolbar.append(tabs, action("Muat ulang", () => load(page), "secondary"));
  view.append(stats, toolbar, detail, el("div", { className: "officer-columns" }, [board, next]));
  content.append(view);

  const tabButtons = {
    tasks: action("Daftar tugas", () => switchTab("tasks"), "quiet"),
    history: action("Riwayat aktivitas", () => switchTab("history"), "quiet"),
  };
  tabs.append(...Object.values(tabButtons));
  let tab = "tasks";
  let page = 1;
  let sequence = 0;
  let counts = null;
  let nextDue = null;
  let summaryUnavailable = false;
  const metricKeys = ["active", "late", "review", "archive"];
  const metrics = Object.fromEntries(metricKeys.map(key => [key, el("button", { type: "button",
    className: `officer-metric officer-metric--${key}`,
    onClick: () => selectQueue(tab === "tasks" && filterSelect.value === key ? "all" : key) }, [
    el("span", { text: queues[key] }), el("strong", { text: "—" }),
  ])]));
  stats.append(...Object.values(metrics));

  function selectQueue(queue) {
    filterSelect.value = queue;
    switchTab("tasks");
  }

  function syncControls() {
    const queue = filterSelect.value;
    for (const [name, button] of Object.entries(tabButtons)) button.setAttribute("aria-pressed", String(name === tab));
    filters.hidden = tab === "history";
    listHeading.textContent = tab === "tasks" ? "Daftar tugas" : "Riwayat aktivitas";
    for (const key of metricKeys) {
      metrics[key].setAttribute("aria-pressed", String(tab === "tasks" && queue === key));
      metrics[key].querySelector("strong").textContent = counts ? formatNumber(counts[key] ?? 0) : "—";
    }
    next.replaceChildren(el("h2", { text: "Tenggat terdekat" }),
      nextDue ? el("div", {}, [
        nextDue.overdue ? badge("Lewat tenggat", "review") : null,
        el("strong", { text: nextDue.summary }),
        el("time", { datetime: nextDue.due_at, text: timeLabel(nextDue.due_at) }),
        action("Buka tugas", () => openTask(nextDue.id, nextDue.summary)),
      ]) : el("p", { text: counts ? "Belum ada tugas aktif dengan tenggat." : summaryUnavailable ? "Tenggat belum dapat dimuat." : "Memuat tenggat…" }),
    );
  }

  function closeDetail() {
    detail.replaceChildren();
  }

  function openTask(id, summary) {
    const panel = taskPanel(id, summary, user, () => load(page));
    const close = action("Tutup detail", closeDetail, "quiet");
    detail.replaceChildren(el("section", { className: "surface officer-detail", ariaLabel: "Detail tugas" }, [
      el("div", { className: "officer-detail-top" }, [el("h2", { text: "Detail tugas" }), close]), panel.details,
    ]));
    panel.reveal("detail");
    detail.scrollIntoView({ block: "start" });
  }

  function switchTab(viewName) {
    tab = viewName;
    closeDetail();
    load();
  }

  function taskCard(task) {
    const panel = taskPanel(task.id, task.summary, user, updated => {
      const queue = filterSelect.value;
      if ((queue === "active" && !isOpen(updated)) || (queue === "late" && !updated.overdue)) {
        load(page, "Pembaruan tersimpan.");
      } else {
        renderCard(updated);
        refreshMetrics();
      }
    });
    const card = el("article", { className: "officer-task-card" });
    function renderCard(item) {
      const canEdit = isOpen(item) && item.assignee_id === user.id && !item.legacy;
      const revisionRequested = item.latest_update?.action === "RETURN";
      card.replaceChildren(el("div", { className: "officer-task-top" }, [
        el("div", { className: "officer-task-status button-row" }, [
          assignmentBadge(item),
          item.overdue ? badge("Lewat tenggat", "review") : null,
          item.blocker ? badge("Hambatan aktif", "review") : null,
          revisionRequested ? badge("Diminta perbaikan", "review") : null,
        ]),
        el("span", { className: "officer-task-kind", text: item.phase === "ACTION" ? "Tindakan" : assignmentKind(item.kind) }),
      ]), panel.details, el("div", { className: "officer-task-meta" }, [
        el("span", { text: item.location_hint || "Lokasi belum dicatat" }),
        el("time", { datetime: item.due_at || undefined, text: item.due_at ? `Tenggat ${timeLabel(item.due_at)}` : timeLabel(null) }),
      ]), item.latest_update?.note ? el("p", { className: "officer-task-note", text: item.latest_update.note }) : "",
      el("div", { className: "officer-card-actions" }, [
        canEdit ? action("Catat progres", () => panel.reveal("progress"), "primary") : null,
        canEdit ? action("Lapor hasil", () => panel.reveal("report")) : null,
        canEdit ? action(item.blocker ? "Atasi hambatan" : "Laporkan hambatan", () => panel.reveal("block"), "quiet") : null,
        action("Lihat riwayat", () => panel.reveal("history"), "quiet"),
        mapsLink(item),
      ]));
    }
    renderCard(task);
    return card;
  }

  function activityRow(event) {
    return el("li", { className: "officer-activity-item" }, [
      el("time", { datetime: event.created_at, text: timeLabel(event.created_at) }),
      el("div", {}, [
        el("span", { className: "officer-activity-label", text: actionLabels[event.action] || assignmentActions[event.action] || "Pembaruan tugas" }),
        el("strong", { text: event.summary }),
        el("small", { text: event.actor_name }),
        event.note ? el("p", { text: event.note }) : null,
      ]),
      action("Buka tugas", () => openTask(event.task_id, event.summary), "quiet"),
    ]);
  }

  function showEmpty() {
    const filtered = tab === "tasks" && (filterSelect.value !== "all" || search.querySelector("input").value.trim());
    const heading = tab === "history" ? "Belum ada aktivitas" : filtered ? "Belum ada tugas yang cocok" : "Belum ada penugasan";
    const copy = tab === "history" ? "Penugasan, progres, dan keputusan Superadmin akan muncul di sini." :
      filtered ? "Coba status atau kata kunci lain." : "Tugas akan muncul di sini setelah Superadmin menugaskannya.";
    return el("div", { className: "officer-empty" }, [
      el("h3", { text: heading }), el("p", { text: copy }),
      filtered ? action("Reset filter", () => {
        search.querySelector("input").value = "";
        selectQueue("all");
      }) : null,
    ]);
  }

  async function refreshMetrics() {
    const number = sequence;
    try {
      const result = await api("/api/assignments/mine");
      if (number !== sequence) return;
      counts = result.counts;
      nextDue = result.next_due;
      syncControls();
    } catch {
      notice.textContent = "Ringkasan belum bisa diperbarui. Gunakan Muat ulang.";
    }
  }

  async function load(requestedPage = 1, savedMessage = "") {
    const number = ++sequence;
    page = requestedPage;
    syncControls();
    body.setAttribute("aria-busy", "true");
    body.replaceChildren();
    paging.replaceChildren();
    notice.textContent = tab === "tasks" ? "Memuat tugas…" : "Memuat riwayat…";
    try {
      const result = await api(tab === "tasks" ? withQuery("/api/assignments/mine", {
        page, queue: filterSelect.value, search: search.querySelector("input").value.trim(),
      }) : withQuery("/api/assignments/activity", { page }));
      if (number !== sequence) return;
      if (tab === "tasks") {
        counts = result.counts;
        summaryUnavailable = false;
        nextDue = result.next_due;
        syncControls();
      }
      if (!result.items.length && page > 1) { await load(page - 1, savedMessage); return; }
      if (result.items.length) {
        body.replaceChildren(...(tab === "tasks" ? result.items.map(taskCard) : [
          el("ol", { className: "officer-activity" }, result.items.map(activityRow)),
        ]));
      } else body.replaceChildren(showEmpty());
      notice.textContent = savedMessage;
      paging.replaceChildren(
        page > 1 ? action("Sebelumnya", () => load(page - 1)) : "",
        result.has_next ? action("Selanjutnya", () => load(page + 1)) : "",
      );
    } catch (error) {
      if (number !== sequence) return;
      notice.textContent = error.message;
      if (!counts) { summaryUnavailable = true; syncControls(); }
      body.append(action("Coba lagi", () => load(page)));
    } finally {
      if (number === sequence) body.removeAttribute("aria-busy");
    }
  }

  filterSelect.addEventListener("change", () => load());
  filters.addEventListener("submit", event => { event.preventDefault(); load(); });
  await load();
}
