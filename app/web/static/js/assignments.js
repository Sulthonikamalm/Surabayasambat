import { api, submitOnce } from "./api.js";
import { badge, detailValue, el, field, safeHttpUrl } from "./dom.js";
import { formatDate } from "./format.js";

export function assignmentBadge(task) {
  const labels = {
    ASSIGNED: ["Ditugaskan", "running"],
    IN_PROGRESS: ["Sedang dikerjakan", "running"],
    REPORTED: ["Pengecekan perlu ditinjau", "review"],
    ACTION_REVIEW: ["Tindakan perlu ditinjau", "review"],
    AWAITING_DISPATCH: ["Menunggu penugasan tindakan", "review"],
    APPROVED: ["Selesai disetujui", "done"],
    CLOSED_NO_ACTION: ["Ditutup tanpa tindakan", "done"],
    COMPLETED: ["Pengecekan selesai", "done"],
    CANCELLED: ["Dibatalkan", "review"],
  };
  return badge(...(labels[task.status] || ["Status belum tersedia", "review"]));
}

export function assignmentKind(kind) {
  return kind === "CLARIFICATION" ? "Klarifikasi" : "Cek lapangan";
}

export function assignmentDetail(task) {
  const source = safeHttpUrl(task.source_url);
  return [
    assignmentBadge(task),
    el("div", { className: "dialog-grid" }, [
      detailValue("Jenis tugas", assignmentKind(task.kind)),
      detailValue("Petugas", task.assignee_name),
      detailValue("Tenggat (WIB)", task.due_at ? formatDate(task.due_at) : "Belum ditentukan"),
      detailValue("Lokasi rujukan", task.location_hint || "Belum tersedia"),
    ]),
    detailValue("Instruksi", task.instructions || "Belum tersedia"),
    task.source_text ? detailValue("Komentar sumber", task.source_text) : null,
    source ? el("a", { href: source, target: "_blank", rel: "noopener noreferrer", text: "Buka postingan sumber" }) : null,
  ];
}

export async function openAssignmentForm(ctx, issue, onSaved, caseRef = null) {
  const active = (await api("/api/admin/users")).filter(account => account.active);
  if (!active.length) {
    ctx.openDialog({ title: "Tugaskan temuan", body: [
      el("p", { text: "Buat atau aktifkan akun Petugas sebelum memberi tugas." }),
      el("a", { href: "/account", text: "Kelola Akun Petugas" }),
    ] });
    return;
  }
  const kind = field({ id: "assignment-kind", name: "kind", label: "Jenis tugas", value: caseRef ? "FIELD_CHECK" : "CLARIFICATION",
    options: [...(caseRef ? [] : [{ value: "CLARIFICATION", label: "Tugaskan klarifikasi" }]),
      { value: "FIELD_CHECK", label: "Tugaskan cek lapangan" }] });
  const officer = field({ id: "assignment-officer", name: "assignee_id", label: "Petugas", required: true,
    options: [{ value: "", label: "Pilih petugas" }, ...active.map(a => ({ value: a.id, label: `${a.name} · ${a.username}` }))] });
  const location = field({ id: "assignment-location", name: "location_hint", label: "Lokasi rujukan",
    value: issue.locationStatus === "RESOLVED" ? issue.location : "" });
  const setLocationRequired = () => {
    location.querySelector("input").required = kind.querySelector("select").value === "FIELD_CHECK";
  };
  kind.addEventListener("change", setLocationRequired);
  setLocationRequired();
  const instructions = field({ id: "assignment-instructions", name: "instructions", label: "Instruksi", type: "textarea", required: true });
  instructions.querySelector("textarea").maxLength = 2000;
  const due = field({ id: "assignment-due", name: "due_at", label: "Tenggat (WIB)", type: "datetime-local", required: true });
  const feedback = el("p", { role: "alert" });
  const submit = el("button", { type: "submit", className: "button button-primary", text: "Simpan penugasan" });
  const form = el("form", { className: "staff-form" }, [kind, officer, instructions, location, due, feedback, submit]);

  form.addEventListener("submit", event => {
    event.preventDefault();
    submitOnce(submit, async () => {
      const data = Object.fromEntries(new FormData(form));
      try {
        data.due_at += ":00+07:00";
        data.finding_ref = issue.assignment_ref;
        if (caseRef) {
          await api(`/api/case-matching/${encodeURIComponent(data.finding_ref)}/recurrence`, {
            method: "POST", json: { case_ref: caseRef, decision: "RECHECK", assignment: data },
          });
        } else {
          await api("/api/assignments", { method: "POST", json: data });
        }
        ctx.closeDialog();
        ctx.toast("Penugasan tersimpan.");
        await onSaved();
      } catch (error) {
        feedback.textContent = error.message;
        if (error.status === 409) await onSaved();
      }
    });
  });
  ctx.openDialog({ title: caseRef ? "Tugaskan cek ulang" : "Tugaskan temuan", description: issue.summary, body: [form] });
}
