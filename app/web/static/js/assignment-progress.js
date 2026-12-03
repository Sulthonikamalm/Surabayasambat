import { api, submitOnce, withQuery } from "./api.js";
import {
  assignmentBadge,
  assignmentDetail,
  assignmentKind,
  igReplyBadge,
  publicTrackingBox,
  trackingCodePill,
} from "./assignments.js?v=20261202-24";
import { badge, detailValue, el, field } from "./dom.js";
import { formatDate } from "./format.js";

export const assignmentActions = {
  ASSIGNED: "Tugas dibuat",
  PROGRESS: "Catat progres",
  BLOCK: "Laporkan hambatan",
  UNBLOCK: "Tandai hambatan teratasi",
  REPORT_RESULT: "Hasil pengecekan dikirim",
  REPORT_ACTION: "Hasil tindakan dikirim",
  APPROVE: "Hasil disetujui",
  RETURN: "Perbaikan diminta",
  CLOSE: "Ditutup tanpa tindakan",
  DISPATCH: "Tindakan ditugaskan",
};

const results = {
  CLARIFICATION: { CONFIRMED: "Terkonfirmasi", NOT_CONFIRMED: "Tidak terkonfirmasi", INCONCLUSIVE: "Belum dapat dipastikan" },
  FIELD_CHECK: { CONFIRMED: "Terbukti di lapangan", NOT_FOUND: "Tidak ditemukan",
    INCONCLUSIVE: "Belum dapat dipastikan", WRONG_LOCATION: "Lokasi tidak sesuai" },
};

const choices = entries => Object.entries(entries).map(([value, label]) => ({ value, label }));
const timestamp = value => value ? `${formatDate(value)} WIB` : "Belum ditentukan";
const taskPath = id => `/api/assignments/${encodeURIComponent(id)}`;

export function taskSummary(task) {
  return [
    el("div", { className: "staff-toolbar" }, [
      assignmentBadge(task),
      trackingCodePill(task),
      igReplyBadge(task),
      task.overdue ? badge("Lewat tenggat", "review") : null,
      task.blocker ? badge("Hambatan aktif", "review") : null,
    ]),
    el("p", { text: [assignmentKind(task.kind), task.assignee_name, `Tenggat ${timestamp(task.due_at)}`].filter(Boolean).join(" · ") }),
    task.latest_update ? detailValue("Catatan terbaru", task.latest_update.note) : null,
    task.blocker ? detailValue("Hambatan aktif", task.blocker) : null,
  ].filter(Boolean);
}

function evidence(task, event, description) {
  const href = `${taskPath(task.id)}/evidence/${event.revision}`;
  return el("a", { href, target: "_blank", rel: "noopener", ariaLabel: `Buka ${description.toLowerCase()}` }, [
    el("img", { src: href, loading: "lazy", alt: description }),
  ]);
}

function taskHistory(task) {
  return el("ol", { className: "staff-history" }, task.history.map(event => el("li", {}, [
    el("strong", { text: assignmentActions[event.action] }),
    el("small", { text: [event.phase === "ACTION" ? "Tindakan" : "Pengecekan", event.actor_name,
      timestamp(event.created_at)].join(" · ") }),
    event.result ? detailValue("Hasil", results[task.kind][event.result]) : null,
    el("p", { text: event.note }),
    event.has_evidence ? evidence(task, event, event.phase === "ACTION" ? "Foto tindakan" : "Foto pengecekan") : null,
  ])));
}

function taskStages(task) {
  const stages = [["CHECK", "Pengecekan", task.check_assignee_name, task.check_due_at, task.instructions],
    ["ACTION", "Tindakan", task.action_assignee_name, task.action_due_at, task.action_instructions]];
  return el("div", { className: "staff-stage-grid" }, stages.map(([phase, label, officer, due, instructions]) => {
    const report = task.history.find(event => event.phase === phase && ["REPORT_RESULT", "REPORT_ACTION"].includes(event.action));
    return el("section", { className: "staff-stage" }, [
      el("h3", { text: label }),
      officer ? el("p", { text: `${officer} · Tenggat ${timestamp(due)}` }) : el("p", { text: "Belum ditugaskan" }),
      phase === "ACTION" && instructions ? detailValue("Instruksi tindakan", instructions) : null,
      report?.result ? detailValue("Hasil", results[task.kind][report.result]) : null,
      report ? detailValue("Catatan laporan", report.note) : null,
      report?.has_evidence ? evidence(task, report, `Foto ${label.toLowerCase()}`) : null,
    ]);
  }));
}

let panelNumber = 0;

export function taskPanel(id, fallbackSummary, user, onSaved, open = false) {
  const admin = user.role === "ADMIN";
  const prefix = `panel-${++panelNumber}`;
  const heading = el("summary", { text: fallbackSummary });
  const body = el("div", { className: "staff-task-detail" });
  const preview = el("div", { className: "staff-task-preview" });
  const details = el("details", { className: "staff-task", open }, [heading, body]);
  const feedback = el("p", { role: "status" });
  const formArea = el("div");
  const record = el("div");
  const timeline = el("div", { className: "staff-task-timeline" });
  const historyTitle = el("h3", { text: "Riwayat pembaruan", tabindex: "-1" });
  timeline.append(historyTitle);
  body.append(record, formArea, feedback, timeline);
  let current;
  let inFlight = false;
  let requestedFocus;

  function control(name, label, attributes = {}) {
    return field({ id: `${prefix}-${name}`, name, label, ...attributes });
  }

  async function refresh() {
    current = await api(taskPath(id));
    heading.textContent = current.tracking_code ? `#${current.tracking_code} · ${current.summary}` : current.summary;
    const trackingBox = admin && !current.legacy && current.tracking_code
      ? publicTrackingBox(current, {
        onUpdated: updated => {
          current = { ...current, ...updated };
          onSaved(current);
        },
      })
      : null;
    record.replaceChildren(...[
      ...assignmentDetail(current, { showIgReply: admin }), current.overdue ? badge("Lewat tenggat", "review") : null,
      current.blocker ? detailValue("Hambatan aktif", current.blocker) : null,
      trackingBox,
      current.legacy ? null : taskStages(current),
    ].filter(Boolean));
    timeline.replaceChildren(historyTitle, taskHistory(current));
  }

  function formFor(endpoint, title, fields, prepare, multipart = false) {
    const submit = el("button", { type: "submit", className: "button button-primary", text: title });
    const form = el("form", { className: "staff-form" }, [...fields, submit]);
    let previous;
    form.addEventListener("submit", event => {
      event.preventDefault();
      submitOnce(submit, async () => {
        try {
          const data = Object.fromEntries(new FormData(form));
          const file = data.photo;
          if (file?.size > 3_000_000) throw new Error("Ukuran foto maksimal 3 MB.");
          if (!file?.size) delete data.photo;
          const prepared = { ...prepare(data), revision: current.revision };
          const signature = JSON.stringify({ ...prepared, photo: file?.size ? [file.name, file.lastModified, file.size] : null });
          if (signature !== previous?.signature) previous = { signature, requestId: crypto.randomUUID() };
          prepared.request_id = previous.requestId;
          const options = { method: "POST", json: prepared };
          if (multipart) {
            options.body = new FormData();
            for (const [key, value] of Object.entries(prepared)) options.body.append(key, value);
            delete options.json;
          }
          await api(`${taskPath(id)}/${endpoint}`, options);
          feedback.textContent = "Pembaruan tersimpan.";
          formArea.replaceChildren();
          await refresh();
          onSaved(current);
          await buildForms();
        } catch (error) {
          feedback.textContent = error.message;
          if (error.status === 409) {
            const previousState = `${current.status}/${current.phase}`;
            try {
              await refresh();
              if (previousState !== `${current.status}/${current.phase}`) await buildForms();
            } catch (loadError) { feedback.textContent += ` ${loadError.message}`; }
          }
        }
      });
    });
    return form;
  }

  async function buildForms() {
    formArea.replaceChildren();
    if (current.legacy) return;
    const note = () => control("note", "Catatan", { type: "textarea", required: true });
    if (admin && current.status === "AWAITING_DISPATCH") {
      const accounts = (await api("/api/admin/users")).filter(account => account.active);
      if (!accounts.length) {
        formArea.append(el("p", { text: "Aktifkan akun petugas untuk menugaskan tindakan." }));
        return;
      }
      formArea.append(formFor("dispatch", "Tugaskan tindakan", [
        control("assignee_id", "Petugas tindakan", { required: true, options: [
          { value: "", label: "Pilih petugas" }, ...accounts.map(account => ({ value: account.id, label: account.name })),
        ] }),
        control("instructions", "Instruksi tindakan", { type: "textarea", required: true }),
        control("due_at", "Tenggat tindakan (WIB)", { type: "datetime-local", required: true }),
      ], data => ({ ...data, due_at: `${data.due_at}:00+07:00` })));
    } else if (admin && ["REPORTED", "ACTION_REVIEW"].includes(current.status)) {
      const returnOption = { value: "RETURN", label: "Minta perbaikan" };
      const canApprove = current.phase === "ACTION" ||
        (current.result === "CONFIRMED" && (current.kind !== "FIELD_CHECK" || current.latest_update.has_evidence));
      const canClose = current.phase === "CHECK" && current.result !== "CONFIRMED";
      const decision = control("decision", "Keputusan", { required: true, options: [
        { value: "", label: "Pilih keputusan" },
        ...(canApprove ? [{ value: "APPROVE", label: "Setujui hasil" }] : []),
        returnOption,
        ...(canClose ? [{ value: "CLOSE", label: "Tutup tanpa tindakan" }] : []),
      ] });
      const reason = control("note", "Alasan keputusan", { type: "textarea" });
      const select = decision.querySelector("select");
      select.addEventListener("change", () => { reason.querySelector("textarea").required = select.value !== "APPROVE"; });
      if (!canApprove && !canClose) formArea.append(el("p", { text: "Minta petugas melengkapi foto pengecekan." }));
      formArea.append(formFor("reviews", "Simpan keputusan", [decision, reason], data => data));
    } else if (!admin && current.assignee_id === user.id && ["ASSIGNED", "IN_PROGRESS"].includes(current.status)) {
      const activeActions = { PROGRESS: assignmentActions.PROGRESS, BLOCK: assignmentActions.BLOCK };
      if (current.blocker) activeActions.UNBLOCK = assignmentActions.UNBLOCK;
      formArea.append(formFor("updates", "Simpan pembaruan", [
        control("action", "Jenis pembaruan", { options: choices(activeActions) }), note(),
      ], data => data));

      const isAction = current.phase === "ACTION";
      const result = isAction ? null : control("result", "Hasil pengecekan", { required: true,
        options: [{ value: "", label: "Pilih hasil" }, ...choices(results[current.kind])] });
      const photo = control("photo", "Foto bukti", { type: "file", required: isAction, help: "JPG, PNG, atau WebP. Maksimal 3 MB." });
      photo.querySelector("input").accept = "image/jpeg,image/png,image/webp";
      const resultSelect = result?.querySelector("select");
      resultSelect?.addEventListener("change", () => {
        photo.querySelector("input").required = current.kind === "FIELD_CHECK" && resultSelect.value === "CONFIRMED";
      });
      formArea.append(el("h3", { text: isAction ? "Lapor hasil tindakan" : "Lapor hasil pengecekan" }),
        formFor("reports", "Kirim laporan", [result, control("note", "Catatan laporan",
          { id: `${prefix}-report-note`, type: "textarea", required: true }), photo],
        data => ({ ...data, phase: current.phase }), true));
    }
  }

  function focusSection() {
    const target = requestedFocus;
    if (!target) return;
    requestedFocus = undefined;
    const forms = formArea.querySelectorAll("form");
    if (target === "block") {
      const action = forms[0]?.querySelector('select[name="action"]');
      if (action) action.value = current.blocker ? "UNBLOCK" : "BLOCK";
    }
    if (target === "progress") {
      const action = forms[0]?.querySelector('select[name="action"]');
      if (action) action.value = "PROGRESS";
    }
    const element = target === "history" ? historyTitle : target === "detail" ? heading :
      forms[target === "report" ? 1 : 0]?.querySelector('textarea[name="note"]');
    (element || heading).focus();
  }

  function reveal(target) {
    details.open = true;
    requestedFocus = target;
    if (inFlight) return;
    if (current) focusSection();
    else load();
  }

  async function load() {
    if (inFlight) return;
    inFlight = true;
    try {
      await refresh();
      feedback.textContent = "";
      await buildForms();
      focusSection();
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
  return { details, preview, reveal };
}

export async function showAssignments({ user, title, content, report, section, button }) {
  const admin = user.role === "ADMIN";
  title.textContent = admin ? "Semua Penugasan" : "Tugas Saya";
  const list = el("div");
  const paging = el("div", { className: "staff-toolbar" });
  const filters = el("form", { className: "staff-toolbar staff-task-filters" });
  const directId = admin && new URLSearchParams(location.search).get("tugas");
  if (directId) content.append(section("Detail penugasan", taskPanel(directId, "Detail tugas", user, () => load(), true).details));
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
        const panel = taskPanel(task.id, task.summary, user,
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
      "": "Semua status", ASSIGNED: "Ditugaskan", IN_PROGRESS: "Sedang dikerjakan", REPORTED: "Pengecekan perlu ditinjau",
      ACTION_REVIEW: "Tindakan perlu ditinjau", AWAITING_DISPATCH: "Menunggu penugasan tindakan",
      APPROVED: "Selesai disetujui", CLOSED_NO_ACTION: "Ditutup tanpa tindakan",
      COMPLETED: "Pengecekan selesai", CANCELLED: "Dibatalkan",
    }) }), ...[["review", "Perlu ditinjau"], ["blocked", "Hambatan aktif"], ["late", "Lewat tenggat"]].map(([name, label]) =>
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
