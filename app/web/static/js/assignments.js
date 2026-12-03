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

export function igReplyBadge(task) {
  if (!task || task.legacy || !task.tracking_code) return null;
  const replied = task.ig_reply?.status === "REPLIED";
  return badge(replied ? "Sudah dibalas IG" : "Belum dibalas IG", replied ? "done" : "review");
}

export function trackingCodePill(task) {
  if (!task || task.legacy || !task.tracking_code) return null;
  return el("a", {
    className: "tracking-code-chip",
    href: `/lacak/${encodeURIComponent(task.tracking_code)}`,
    target: "_blank",
    rel: "noopener noreferrer",
    text: `#${task.tracking_code}`,
    title: "Buka halaman pelacakan publik",
  });
}

export function assignmentKind(kind) {
  return kind === "CLARIFICATION" ? "Klarifikasi" : "Cek lapangan";
}

async function copyClipboard(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    try {
      const area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "true");
      document.body.append(area);
      area.select();
      const ok = document.execCommand("copy");
      area.remove();
      return ok;
    } catch {
      return false;
    }
  }
}

export function resolvedTrackingUrl(task) {
  if (!task?.tracking_code) return "";
  return `${window.location.origin}/lacak/${encodeURIComponent(task.tracking_code)}`;
}

export function resolvedIgReplyTemplate(task) {
  const url = resolvedTrackingUrl(task);
  if (task?.ig_reply_template) {
    if (task.tracking_url && url && task.tracking_url !== url) {
      return task.ig_reply_template.replaceAll(task.tracking_url, url);
    }
    return task.ig_reply_template;
  }
  const code = task?.tracking_code || "";
  return `Halo dulur, aduan terkait ${task?.summary || "keluhan warga"} sudah kami terima dan sedang ditindaklanjuti petugas. Pantau progresnya secara transparan di ${url} (Kode: #${code}).`;
}

export function publicTrackingBox(task, { onUpdated, notify } = {}) {
  if (!task || task.legacy || !task.tracking_code) return null;
  const code = task.tracking_code;
  const trackUrl = resolvedTrackingUrl(task);
  const sourceUrl = safeHttpUrl(task.source_url);
  let replied = task.ig_reply?.status === "REPLIED";
  let repliedAt = task.ig_reply?.replied_at || null;

  const statusSlot = el("span", { className: "ig-reply-status-slot" });
  const feedback = el("p", { className: "ig-reply-feedback", role: "status" });
  const textarea = el("textarea", {
    className: "ig-reply-textarea",
    rows: "3",
    ariaLabel: "Draf balasan komentar Instagram",
    value: resolvedIgReplyTemplate(task),
  });
  textarea.value = resolvedIgReplyTemplate(task);

  const toggleReplyButton = el("button", {
    type: "button",
    className: "button button-secondary",
  });

  function syncReplyState() {
    statusSlot.replaceChildren(...[
      badge(replied ? "Sudah dibalas IG" : "Belum dibalas IG", replied ? "done" : "review"),
      replied && repliedAt
        ? el("small", { className: "ig-reply-time", text: `Ditandai ${formatDate(repliedAt)} WIB` })
        : null,
    ].filter(Boolean));
    toggleReplyButton.textContent = replied ? "Batalkan tanda dibalas" : "Tandai sudah dibalas di IG";
  }

  toggleReplyButton.addEventListener("click", async () => {
    await submitOnce(toggleReplyButton, async () => {
      try {
        const updated = await api(`/api/assignments/${encodeURIComponent(task.id)}/ig-reply`, {
          method: "POST",
          json: { replied: !replied, mode: "manual_assist" },
        });
        replied = updated.ig_reply?.status === "REPLIED";
        repliedAt = updated.ig_reply?.replied_at || null;
        feedback.textContent = replied
          ? "Status tercatat: balasan kode lacak sudah dikirim ke warga di Instagram."
          : "Status dikembalikan ke belum dibalas.";
        notify?.(feedback.textContent);
        onUpdated?.(updated);
      } catch (error) {
        feedback.textContent = error.message;
      }
    });
    syncReplyState();
  });

  const copyAndOpenBtn = el("button", {
    type: "button",
    className: "button button-primary",
    text: sourceUrl ? "Salin Balasan IG & Buka Postingan" : "Salin Balasan IG",
    onClick: async () => {
      const ok = await copyClipboard(textarea.value);
      if (sourceUrl) window.open(sourceUrl, "_blank", "noopener,noreferrer");
      const msg = ok
        ? (sourceUrl ? `Balasan #${code} disalin & postingan IG dibuka.` : `Balasan #${code} berhasil disalin.`)
        : "Gagal menyalin otomatis. Silakan salin manual dari kotak teks di atas.";
      feedback.textContent = msg;
      notify?.(msg);
    },
  });

  const copyOnlyBtn = sourceUrl
    ? el("button", {
      type: "button",
      className: "button button-secondary",
      text: "Salin Teks Saja",
      onClick: async () => {
        const ok = await copyClipboard(textarea.value);
        const msg = ok ? `Teks balasan #${code} disalin.` : "Salin manual dari kotak teks di atas.";
        feedback.textContent = msg;
        notify?.(msg);
      },
    })
    : null;

  const copyCodeBtn = el("button", {
    type: "button",
    className: "button button-quiet",
    text: "Salin Kode",
    onClick: async () => {
      const ok = await copyClipboard(`#${code}`);
      const msg = ok ? `Kode #${code} disalin.` : `Kode lacak: #${code}`;
      feedback.textContent = msg;
      notify?.(msg);
    },
  });

  syncReplyState();

  return el("section", { className: "ig-reply-card", ariaLabel: "Kode Lacak Publik dan Balasan Instagram" }, [
    el("div", { className: "ig-reply-header" }, [
      el("div", { className: "ig-reply-title-row" }, [
        el("strong", { text: "Keterbukaan Publik" }),
        trackingCodePill(task),
        statusSlot,
      ]),
      el("div", { className: "ig-reply-links" }, [
        el("a", {
          href: `/lacak/${encodeURIComponent(code)}`,
          target: "_blank",
          rel: "noopener noreferrer",
          className: "ig-reply-preview-link",
          text: "Buka halaman /lacak →",
        }),
        copyCodeBtn,
      ]),
    ]),
    el("p", {
      className: "ig-reply-url",
      text: `Tautan warga (tanpa login): ${trackUrl}`,
    }),
    el("label", { className: "ig-reply-label" }, [
      el("span", { text: "Draf balasan komentar Instagram (siap tempel):" }),
      textarea,
    ]),
    el("div", { className: "button-row ig-reply-actions" }, [
      copyAndOpenBtn,
      copyOnlyBtn,
      toggleReplyButton,
    ]),
    feedback,
  ]);
}

export function assignmentDetail(task, { showIgReply = true } = {}) {
  const source = safeHttpUrl(task.source_url);
  return [
    el("div", { className: "staff-toolbar" }, [
      assignmentBadge(task),
      trackingCodePill(task),
      showIgReply ? igReplyBadge(task) : null,
    ]),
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

function openTrackingIssuedDialog(ctx, createdTask, onUpdated) {
  const box = publicTrackingBox(createdTask, {
    onUpdated,
    notify: msg => ctx.toast(msg),
  });
  ctx.openDialog({
    title: `Kode Lacak Publik Terbit: #${createdTask.tracking_code}`,
    description: "Penugasan tersimpan. Bagikan kode lacak ini pada balasan komentar warga di Instagram agar progresnya dapat dipantau tanpa login.",
    body: [box],
  });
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
        let createdTask = null;
        if (caseRef) {
          const linked = await api(`/api/case-matching/${encodeURIComponent(data.finding_ref)}/recurrence`, {
            method: "POST", json: { case_ref: caseRef, decision: "RECHECK", assignment: data },
          });
          if (linked?.assignment_ref && !String(linked.assignment_ref).startsWith("legacy-")) {
            createdTask = await api(`/api/assignments/${encodeURIComponent(linked.assignment_ref)}`).catch(() => null);
          }
        } else {
          createdTask = await api("/api/assignments", { method: "POST", json: data });
        }
        ctx.closeDialog();
        ctx.toast(createdTask?.tracking_code
          ? `Penugasan tersimpan · Kode Lacak #${createdTask.tracking_code}`
          : "Penugasan tersimpan.");
        await onSaved();
        if (createdTask?.tracking_code) {
          openTrackingIssuedDialog(ctx, createdTask, onSaved);
        }
      } catch (error) {
        feedback.textContent = error.message;
        if (error.status === 409) await onSaved();
      }
    });
  });
  ctx.openDialog({ title: caseRef ? "Tugaskan cek ulang" : "Tugaskan temuan", description: issue.summary, body: [form] });
}
