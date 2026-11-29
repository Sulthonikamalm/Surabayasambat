import { api, submitOnce, withQuery } from "./api.js";
import { assignmentBadge, assignmentDetail, assignmentKind } from "./assignments.js";
import { badge, detailValue, el, field } from "./dom.js";
import { formatDate } from "./format.js";

const actions = {
  ASSIGNED: "Tugas dibuat",
  PROGRESS: "Catat progres",
  BLOCK: "Laporkan hambatan",
  UNBLOCK: "Tandai hambatan teratasi",
  REPORT_RESULT: "Lapor hasil",
};

const results = {
  CLARIFICATION: { CONFIRMED: "Terkonfirmasi", NOT_CONFIRMED: "Tidak terkonfirmasi", INCONCLUSIVE: "Belum dapat dipastikan" },
  FIELD_CHECK: { CONFIRMED: "Terbukti di lapangan", NOT_FOUND: "Tidak ditemukan",
    INCONCLUSIVE: "Belum dapat dipastikan", WRONG_LOCATION: "Lokasi tidak sesuai" },
};

const choices = entries => Object.entries(entries).map(([value, label]) => ({ value, label }));
const timestamp = value => value ? `${formatDate(value)} WIB` : "Belum ditentukan";
const taskPath = id => `/api/assignments/${encodeURIComponent(id)}`;

function taskSummary(task) {
  return [
    el("div", { className: "staff-toolbar" }, [
      assignmentBadge(task),
      task.overdue ? badge("Lewat tenggat", "review") : null,
      task.blocker ? badge("Hambatan aktif", "review") : null,
    ]),
    el("p", { text: [assignmentKind(task.kind), task.assignee_name, `Tenggat ${timestamp(task.due_at)}`].filter(Boolean).join(" · ") }),
    task.latest_update ? detailValue("Catatan terbaru", task.latest_update.note) : null,
    task.blocker ? detailValue("Hambatan aktif", task.blocker) : null,
  ];
}

function taskHistory(task) {
  return el("ol", { className: "staff-history" }, task.history.map(update => el("li", {}, [
    el("strong", { text: actions[update.action] }),
    el("small", { text: `${update.actor_name} · ${timestamp(update.created_at)}` }),
    update.result ? detailValue("Hasil", results[task.kind][update.result]) : null,
    el("p", { text: update.note }),
  ])));
}

function taskPanel(id, fallbackSummary, admin, onSaved, open = false) {
  const heading = el("summary", { text: fallbackSummary });
  const body = el("div", { className: "staff-task-detail" });
  const preview = el("div", { className: "staff-task-preview" });
  const details = el("details", { className: "staff-task", open }, [heading, body]);
  const feedback = el("p", { role: "status" });
  const formArea = el("div");
  const record = el("div");
  body.append(record, formArea, feedback);
  let current;
  let pending;
  let inFlight = false;

  async function refresh() {
    current = await api(taskPath(id));
    heading.textContent = current.summary;
    record.replaceChildren(...[
      ...assignmentDetail(current), current.overdue ? badge("Lewat tenggat", "review") : null,
      current.blocker ? detailValue("Hambatan aktif", current.blocker) : null,
      el("h3", { text: "Riwayat pembaruan" }), taskHistory(current),
    ].filter(Boolean));
    const unblock = formArea.querySelector('option[value="UNBLOCK"]');
    if (unblock) unblock.disabled = !current.blocker;
    if (current.status === "REPORTED") formArea.querySelector("fieldset")?.setAttribute("disabled", "");
  }

  function buildForm() {
    const action = field({ id: `action-${id}`, name: "action", label: "Jenis pembaruan", value: "PROGRESS",
      options: choices(Object.fromEntries(Object.entries(actions).filter(([value]) => value !== "ASSIGNED"))) });
    const actionSelect = action.querySelector("select");
    actionSelect.querySelector('option[value="UNBLOCK"]').disabled = !current.blocker;
    const result = field({ id: `result-${id}`, name: "result", label: "Hasil",
      options: [{ value: "", label: "Pilih hasil" }, ...choices(results[current.kind])] });
    const resultSelect = result.querySelector("select");
    const note = field({ id: `note-${id}`, name: "note", label: "Catatan", type: "textarea", required: true });
    note.querySelector("textarea").maxLength = 2000;
    const submit = el("button", { type: "submit", className: "button button-primary", text: "Simpan pembaruan" });
    const form = el("form", { className: "staff-form" }, [el("fieldset", { className: "staff-form staff-update-fields" }, [
      action, result, note, submit,
    ])]);
    const showResult = () => {
      result.hidden = actionSelect.value !== "REPORT_RESULT";
      resultSelect.disabled = result.hidden;
      resultSelect.required = !result.hidden;
    };
    actionSelect.addEventListener("change", showResult);
    showResult();
    form.addEventListener("submit", event => {
      event.preventDefault();
      submitOnce(submit, async () => {
        const data = Object.fromEntries(new FormData(form));
        const draft = { ...data, revision: current.revision };
        const signature = JSON.stringify(draft);
        if (pending?.signature !== signature) pending = { signature, id: crypto.randomUUID() };
        try {
          await api(`${taskPath(id)}/updates`, { method: "POST", json: { ...draft, request_id: pending.id } });
        } catch (error) {
          feedback.textContent = error.message;
          if (error.status === 409) {
            try { await refresh(); } catch (loadError) { feedback.textContent += ` ${loadError.message}`; }
          }
          return;
        }
        pending = null;
        form.reset();
        showResult();
        feedback.textContent = "Pembaruan tersimpan.";
        try { await refresh(); onSaved(current); }
        catch (error) { feedback.textContent = `Pembaruan tersimpan. ${error.message}`; }
      });
    });
    formArea.append(form);
  }

  async function load() {
    if (inFlight) return;
    inFlight = true;
    try {
      await refresh();
      feedback.textContent = "";
      if (!admin && !current.legacy && current.status !== "REPORTED" && !formArea.firstChild) buildForm();
    } catch (error) {
      feedback.replaceChildren(error.message, " ", el("button", {
        type: "button", className: "button button-quiet", text: "Coba lagi", onClick: load,
      }));
    } finally {
      inFlight = false;
    }
  }
  details.addEventListener("toggle", () => { if (details.open && !current) load(); });
  if (open) load();
  return { details, preview };
}

export async function showAssignments({ user, title, content, report, section, button }) {
  const admin = user.role === "ADMIN";
  title.textContent = admin ? "Semua Penugasan" : "Tugas Saya";
  const list = el("div");
  const paging = el("div", { className: "staff-toolbar" });
  const filters = el("form", { className: "staff-toolbar staff-task-filters" });
  const directId = admin && new URLSearchParams(location.search).get("tugas");
  if (directId) content.append(section("Detail penugasan", taskPanel(directId, "Detail tugas", true, () => {}, true).details));
  content.append(section("", admin ? filters : null, list, paging));

  let loadNumber = 0;
  async function load(page = 1) {
    const number = ++loadNumber;
    report("");
    try {
      const params = { ...Object.fromEntries(new FormData(filters)), page };
      const result = await api(withQuery(`/api/assignments/${admin ? "all" : "mine"}`, params));
      if (number !== loadNumber) return;
      list.replaceChildren(...result.items.map(task => {
        const panel = taskPanel(task.id, task.summary, admin,
          updated => panel.preview.replaceChildren(...taskSummary(updated)));
        panel.preview.replaceChildren(...taskSummary(task));
        return el("article", { className: "staff-task-row" }, [panel.details, panel.preview]);
      }));
      if (!result.items.length) list.append(el("p", { text: "Belum ada tugas pada halaman ini." }));
      paging.replaceChildren(
        ...(page > 1 ? [button("Sebelumnya", () => load(page - 1))] : []),
        ...(result.has_next ? [button("Selanjutnya", () => load(page + 1))] : []),
      );
    } catch (error) {
      if (number !== loadNumber) return;
      report(error.message, true);
      paging.replaceChildren(button("Coba lagi", () => load(page)));
    }
  }

  if (admin) {
    const officers = field({ id: "assignee_id", label: "Petugas", options: [{ value: "", label: "Semua petugas" }] });
    filters.append(officers, field({ id: "status", label: "Status", options: choices({
      "": "Semua status", ASSIGNED: "Ditugaskan", IN_PROGRESS: "Sedang dikerjakan", REPORTED: "Hasil dilaporkan",
      COMPLETED: "Pengecekan selesai", CANCELLED: "Dibatalkan",
    }) }), ...[["blocked", "Hambatan aktif"], ["late", "Lewat tenggat"]].map(([name, label]) =>
      el("label", {}, [el("input", { type: "checkbox", name, value: "true" }), ` ${label}`])),
    button("Muat ulang", () => load()));
    filters.addEventListener("change", () => load());
    filters.addEventListener("submit", event => { event.preventDefault(); load(); });
    try {
      const accounts = await api("/api/admin/users");
      officers.querySelector("select").append(...accounts.map(account => el("option", { value: account.id, text: account.name })));
    } catch (error) { officers.querySelector("select").disabled = true; }
  }
  await load();
}
