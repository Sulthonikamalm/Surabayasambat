import { api, withQuery } from "../api.js";
import { taskPanel, taskSummary } from "../assignment-progress.js?v=20261202-24";
import { badge, clear, el, empty, errorState, field, pageHeading, surfaceHeader } from "../dom.js";
import { formatNumber } from "../format.js";

const STATUS_OPTIONS = [
  { value: "", label: "Semua status" },
  { value: "ASSIGNED", label: "Ditugaskan" },
  { value: "IN_PROGRESS", label: "Sedang dikerjakan" },
  { value: "REPORTED", label: "Pengecekan perlu ditinjau" },
  { value: "ACTION_REVIEW", label: "Tindakan perlu ditinjau" },
  { value: "AWAITING_DISPATCH", label: "Menunggu penugasan tindakan" },
  { value: "APPROVED", label: "Selesai disetujui" },
  { value: "CLOSED_NO_ACTION", label: "Ditutup tanpa tindakan" },
  { value: "COMPLETED", label: "Pengecekan selesai" },
  { value: "CANCELLED", label: "Dibatalkan" },
];

let cachedOfficers = null;

function hashParams() {
  const hash = window.location.hash || "";
  const queryIndex = hash.indexOf("?");
  if (queryIndex >= 0) return new URLSearchParams(hash.slice(queryIndex + 1));
  return new URLSearchParams(window.location.search);
}

function summaryCard(label, value, caption, tone = "") {
  return el("article", { className: "summary-card", dataset: tone ? { tone } : {} }, [
    el("span", { text: label }),
    el("strong", { text: formatNumber(value) }),
    el("small", { text: caption }),
  ]);
}

export async function mountAssignments(ctx) {
  let disposed = false;
  let loadNumber = 0;
  let currentPage = 1;

  const summaryMount = el("section", { className: "summary-grid", ariaLabel: "Ringkasan progres penugasan" });
  const focusedMount = el("div", { className: "assignments-focused" });
  const listMount = el("div", { className: "assignments-list" });
  const pagingMount = el("div", { className: "staff-toolbar assignments-paging" });
  const listSubtitle = el("p", { className: "section-subtitle", text: "Memuat daftar penugasan…" });

  const officersField = field({
    id: "assignments-assignee",
    name: "assignee_id",
    label: "Petugas",
    options: [{ value: "", label: "Semua petugas" }],
    className: "field compact-field",
  });
  const officerSelect = officersField.querySelector("select");

  const statusField = field({
    id: "assignments-status",
    name: "status",
    label: "Status",
    options: STATUS_OPTIONS,
    className: "field compact-field",
  });

  const checkboxes = [
    ["review", "Perlu ditinjau"],
    ["blocked", "Hambatan aktif"],
    ["late", "Lewat tenggat"],
    ["ig_pending", "Belum dibalas IG"],
  ].map(([name, label]) => {
    const input = el("input", { type: "checkbox", name, value: "true" });
    return {
      input,
      node: el("label", { className: "assignments-check" }, [input, el("span", { text: label })]),
    };
  });

  const refreshButton = el("button", {
    type: "button",
    className: "button button-secondary",
    text: "Muat ulang",
    onClick: () => load(currentPage),
  });
  const resetButton = el("button", {
    type: "button",
    className: "button button-quiet",
    text: "Atur ulang filter",
    hidden: true,
    onClick: () => {
      filtersForm.reset();
      load(1);
    },
  });

  const filtersForm = el("form", { className: "surface filter-bar assignments-filters" }, [
    el("div", { className: "filter-row" }, [
      officersField,
      statusField,
      el("div", { className: "assignments-checks" }, checkboxes.map(item => item.node)),
      el("div", { className: "button-row assignments-filter-actions" }, [refreshButton, resetButton]),
    ]),
  ]);

  const boardHeader = el("header", { className: "surface-header" }, [
    el("div", {}, [
      el("h2", { className: "section-heading", text: "Progres Penugasan" }),
      listSubtitle,
    ]),
  ]);

  const boardSection = el("section", { className: "surface assignments-board" }, [
    boardHeader,
    el("div", { className: "surface-body" }, [listMount, pagingMount]),
  ]);

  ctx.mount.replaceChildren(el("div", { className: "section-stack assignments-view" }, [
    pageHeading(
      "analysis",
      "Penugasan",
      "Pantau progres pengerjaan, hambatan lapangan, kode lacak publik, dan balasan komentar warga dalam satu halaman.",
    ),
    summaryMount,
    focusedMount,
    filtersForm,
    boardSection,
  ]));

  function renderSummary(counts = {}) {
    const total = Number(counts.total) || 0;
    const active = Number(counts.active) || 0;
    const review = Number(counts.review) || 0;
    const done = Number(counts.done) || 0;
    const late = Number(counts.late) || 0;
    const blocked = Number(counts.blocked) || 0;
    const igPending = Number(counts.ig_pending) || 0;
    const attention = late + blocked;

    summaryMount.replaceChildren(
      summaryCard("Total Penugasan", total, `${formatNumber(active)} aktif · ${formatNumber(igPending)} belum dibalas IG`),
      summaryCard("Perlu Ditinjau", review, "Menunggu persetujuan atau tindakan"),
      summaryCard(
        "Perlu Perhatian",
        attention,
        `${formatNumber(late)} lewat tenggat · ${formatNumber(blocked)} hambatan`,
        attention > 0 ? "urgent" : "",
      ),
      summaryCard("Selesai", done, "Disetujui atau ditutup"),
    );
  }

  function hasActiveFilter() {
    const data = Object.fromEntries(new FormData(filtersForm));
    return Boolean(data.assignee_id || data.status || data.review || data.blocked || data.late || data.ig_pending);
  }

  function renderFocused(taskId) {
    if (!taskId) {
      focusedMount.replaceChildren();
      return;
    }
    const panel = taskPanel(taskId, "Detail penugasan terpilih", ctx.user, () => {
      ctx.toast("Pembaruan penugasan tersimpan.");
      ctx.dataChanged("assignments");
      load(currentPage);
    }, true);
    const closeFocus = el("button", {
      type: "button",
      className: "button button-quiet",
      text: "Tutup sorotan",
      onClick: () => {
        focusedMount.replaceChildren();
        window.history.replaceState(null, "", "#assignments");
      },
    });
    focusedMount.replaceChildren(el("section", { className: "surface assignments-focus-card" }, [
      surfaceHeader("Detail Penugasan Terpilih", "Tinjau progres, riwayat pembaruan, atau ambil keputusan langsung dari sini.", [closeFocus]),
      el("div", { className: "surface-body" }, [panel.details]),
    ]));
  }

  function populateOfficers(accounts) {
    const selected = officerSelect.value;
    officerSelect.replaceChildren(
      el("option", { value: "", text: "Semua petugas" }),
      ...accounts.map(account => el("option", { value: account.id, text: account.name })),
    );
    if (selected) officerSelect.value = selected;
  }

  async function load(page = 1) {
    const number = ++loadNumber;
    currentPage = page;
    const filtered = hasActiveFilter();
    resetButton.hidden = !filtered;
    ctx.setHeaderStatus("Memuat progres penugasan…");

    try {
      const params = { ...Object.fromEntries(new FormData(filtersForm)), page };
      const result = await api(withQuery("/api/assignments/all", params));
      if (disposed || number !== loadNumber) return;

      renderSummary(result.counts);
      const totalShown = result.total_filtered ?? result.items.length;
      listSubtitle.textContent = filtered
        ? `${formatNumber(totalShown)} penugasan cocok dengan filter saat ini.`
        : `${formatNumber(result.counts?.total ?? totalShown)} penugasan tercatat di sistem.`;

      if (!result.items.length) {
        listMount.replaceChildren(empty(
          filtered ? "Tidak ada penugasan yang cocok" : "Belum ada penugasan",
          filtered
            ? "Ubah atau atur ulang filter untuk melihat penugasan lainnya."
            : "Penugasan yang dibuat dari halaman Analisis Masalah akan tampil progresnya di sini.",
          filtered ? el("button", {
            type: "button",
            className: "button button-secondary",
            text: "Atur ulang filter",
            onClick: () => {
              filtersForm.reset();
              load(1);
            },
          }) : null,
        ));
      } else {
        listMount.replaceChildren(...result.items.map(task => {
          const summaryTitle = task.tracking_code ? `#${task.tracking_code} · ${task.summary}` : task.summary;
          const panel = taskPanel(task.id, summaryTitle, ctx.user, updated => {
            panel.preview.replaceChildren(...taskSummary(updated));
            ctx.toast("Pembaruan penugasan tersimpan.");
            ctx.dataChanged("assignments");
            load(currentPage);
          });
          panel.preview.replaceChildren(...taskSummary(task));
          return el("article", { className: "staff-task-row" }, [panel.details, panel.preview]);
        }));
      }

      clear(
        pagingMount,
        page > 1 ? el("button", { type: "button", className: "button button-secondary", text: "Sebelumnya", onClick: () => load(page - 1) }) : null,
        result.has_next ? el("button", { type: "button", className: "button button-secondary", text: "Selanjutnya", onClick: () => load(page + 1) }) : null,
        page > 1 || result.has_next ? badge(`Halaman ${page}`) : null,
      );
      ctx.setHeaderStatus("Progres penugasan siap");
    } catch (error) {
      if (disposed || number !== loadNumber) return;
      listSubtitle.textContent = "Data penugasan belum dapat dimuat.";
      listMount.replaceChildren(errorState(error.message, () => load(page)));
      pagingMount.replaceChildren();
      ctx.setHeaderStatus("Terjadi kendala");
    }
  }

  filtersForm.addEventListener("change", () => load(1));
  filtersForm.addEventListener("submit", event => {
    event.preventDefault();
    load(1);
  });

  const directId = hashParams().get("tugas");
  renderFocused(directId);

  if (cachedOfficers) {
    populateOfficers(cachedOfficers);
    await load(1);
  } else {
    const officersPromise = api("/api/admin/users")
      .then(accounts => {
        cachedOfficers = accounts;
        if (!disposed) populateOfficers(accounts);
      })
      .catch(() => {
        if (!disposed) officerSelect.disabled = true;
      });
    await Promise.all([officersPromise, load(1)]);
  }

  return () => {
    disposed = true;
  };
}
