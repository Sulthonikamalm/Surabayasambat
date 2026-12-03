import { api, submitOnce } from "./api.js";
import { openAssignmentForm } from "./assignments.js?v=20261202-24";
import { badge, detailValue, el, field, safeHttpUrl } from "./dom.js";
import { formatDate } from "./format.js";

const labels = {
  ASSIGNED: "Ditugaskan", IN_PROGRESS: "Sedang dikerjakan", AWAITING_DISPATCH: "Menunggu penugasan tindakan",
  ACTION_REVIEW: "Hasil tindakan ditinjau", APPROVED: "Selesai disetujui", CLOSED: "Ditutup", RESOLVED: "Terselesaikan",
  UNASSIGNED: "Belum ditugaskan", ACKNOWLEDGED: "Diterima",
};

function sourceEvidence(evidence) {
  const internal = /^\/api\/assignments\/[a-f0-9-]{36}\/evidence\/\d+$/.test(evidence.url);
  const href = internal ? evidence.url : safeHttpUrl(evidence.url);
  if (!href) return null;
  return el("a", { href, target: "_blank", rel: "noopener noreferrer", text: evidence.label });
}

export function caseMatching(ctx, issue, onAssigned) {
  const list = el("div", { className: "case-match-list" });
  const feedback = el("p", { role: "status", className: "case-match-message" });
  const section = el("section", { className: "detail-block" }, [
    el("h3", { text: "Kasus terkait" }), feedback, list,
  ]);
  const endpoint = `/api/case-matching/${encodeURIComponent(issue.assignment_ref)}`;
  const admin = ctx.user.role === "ADMIN";

  function act(label, submit, className = "button button-secondary") {
    const node = el("button", { type: "button", text: label, className });
    node.addEventListener("click", () => submitOnce(node, submit));
    return node;
  }

  async function save(path, method, payload, message, after) {
    feedback.textContent = "";
    try {
      await api(endpoint + path, { method, json: payload });
      if (after) await after();
      await load(message);
    } catch (error) { feedback.textContent = error.message; }
  }

  function form(label, control, handler) {
    const button = el("button", { type: "submit", className: "button button-secondary", text: label });
    const formNode = el("form", { className: "staff-form case-match-form" }, [control, button]);
    formNode.addEventListener("submit", event => {
      event.preventDefault();
      submitOnce(button, () => handler(Object.fromEntries(new FormData(formNode))));
    });
    return formNode;
  }

  function card(item, index) {
    const base = { case_ref: item.case_ref };
    const decision = item.recurrence_decision;
    const ticket = form("Simpan nomor tiket", field({
      id: `case-ticket-${index}`, name: "number", label: "Nomor tiket resmi", value: item.official_ticket || "", required: true,
    }), data => save("/ticket", "PUT", { ...base, ...data }, "Nomor tiket tersimpan."));
    ticket.querySelector("input").maxLength = 128;
    const actions = [];
    if (item.recurrence && admin && !decision) {
      actions.push(act("Tugaskan cek ulang", async () => {
        if (issue.assignment?.kind === "FIELD_CHECK") {
          await save("/recurrence", "POST", { ...base, decision: "RECHECK" }, "Cek ulang tercatat.", onAssigned);
        } else {
          try { await openAssignmentForm(ctx, issue, onAssigned, item.case_ref); }
          catch (error) { feedback.textContent = error.message; }
        }
      }, "button button-primary"));
      actions.push(el("details", {}, [
        el("summary", { text: "Abaikan indikasi" }),
        form("Simpan keputusan", field({ id: `case-dismiss-${index}`, name: "note", label: "Alasan",
          required: true, type: "textarea" }), data =>
          save("/recurrence", "POST", { ...base, ...data, decision: "DISMISSED" }, "Keputusan tersimpan.")),
      ]));
    } else if (!item.recurrence && !item.linked) {
      actions.push(act("Tautkan sebagai bukti tambahan", () => save("/links", "POST", base, "Komentar tertaut.")));
    }
    return el("article", { className: "case-match-card" }, [
      el("h4", { text: item.summary }),
      el("div", { className: "button-row" }, [
        badge(labels[item.status] || "Kasus terverifikasi"),
        item.location_review ? badge("Lokasi perlu ditinjau", "review") : null,
        item.recurrence && !decision ? badge("Diduga muncul kembali", "review") : null,
        item.linked ? badge("Bukti tambahan tertaut", "done") : null,
      ]),
      detailValue("Lokasi kasus", item.location || "Belum dicatat"),
      detailValue("Laporan awal", item.reported_at ? `${formatDate(item.reported_at)} WIB` : "Waktu belum diketahui"),
      item.closed_at ? detailValue("Ditutup pada", `${formatDate(item.closed_at)} WIB`) : null,
      el("ul", {}, item.reasons.map(reason => el("li", { text: reason }))),
      item.recurrence ? detailValue("Komentar baru", issue.rawText) : null,
      item.evidence.length ? el("div", { className: "button-row" }, item.evidence.map(sourceEvidence)) : null,
      item.linked_comments.length ? el("details", {}, [
        el("summary", { text: "Komentar yang sudah tertaut" }),
        el("ul", {}, item.linked_comments.map(comment => el("li", { text: comment.text }))),
      ]) : null,
      decision ? el("p", { text: `${decision.decision === "RECHECK" ? "Cek ulang ditugaskan" : "Indikasi diabaikan"} · ${decision.actor_name} · ${formatDate(decision.created_at)} WIB${decision.note ? ` · ${decision.note}` : ""}` }) : null,
      decision?.assignment_ref && admin ? el("a", { href: `#assignments?tugas=${encodeURIComponent(decision.assignment_ref)}`,
        text: "Buka penugasan cek ulang" }) : null,
      ticket,
      ...actions,
    ]);
  }

  async function load(message) {
    feedback.textContent = "Mencari kasus terkait…";
    try {
      const result = await api(endpoint);
      list.replaceChildren(...result.items.map(card));
      const limit = [!result.known_time ? "Waktu terbit asli belum diketahui." : "",
        !result.precise_location ? "Presisi titik belum dapat dipastikan." : ""].filter(Boolean).join(" ");
      feedback.textContent = [message, result.items.length ? "" : "Belum ada kandidat kasus yang cocok.", limit].filter(Boolean).join(" ");
    } catch (error) {
      feedback.replaceChildren(error.message, " ", act("Coba lagi", () => load()));
    }
  }

  load();
  return section;
}
