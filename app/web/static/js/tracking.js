import { badge, el, loading } from "./dom.js";
import { formatDate } from "./format.js";

const form = document.getElementById("track-form");
const input = document.getElementById("track-code-input");
const resultMount = document.getElementById("track-result");
const showcaseSection = document.getElementById("track-showcase");
const showcaseGrid = document.getElementById("track-showcase-grid");
const toastRegion = document.getElementById("track-toast-region");

let activeMap = null;
let lookupSequence = 0;

function toast(message, isError = false) {
  const item = el("div", {
    className: `toast${isError ? " error" : ""}`,
    role: isError ? "alert" : "status",
    text: message,
  });
  toastRegion?.append(item);
  window.setTimeout(() => item.remove(), 4200);
}

function normalizeCodeInput(raw) {
  const cleaned = String(raw || "").trim().replace(/^#/, "").trim().toUpperCase();
  const match = cleaned.match(/^(?:SBY[-\s]?)?(\d{5})$/);
  return match ? `SBY-${match[1]}` : cleaned;
}

function codeFromLocation() {
  const parts = window.location.pathname.split("/").filter(Boolean);
  if (parts[0] === "lacak" && parts[1]) {
    try {
      return decodeURIComponent(parts[1]);
    } catch {
      return parts[1];
    }
  }
  const params = new URLSearchParams(window.location.search);
  return params.get("kode") || params.get("code") || "";
}

function formatWib(value) {
  return value ? `${formatDate(value)} WIB` : "Belum tersedia";
}

function destroyMap() {
  if (activeMap) {
    activeMap.remove();
    activeMap = null;
  }
}

async function copyText(text, okMessage) {
  try {
    await navigator.clipboard.writeText(text);
    toast(okMessage);
  } catch {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "true");
    document.body.append(area);
    area.select();
    document.execCommand("copy");
    area.remove();
    toast(okMessage);
  }
}

function renderState(badgeLabel, headingText, bodyText, { showRetryButton = true } = {}) {
  destroyMap();
  document.title = `${badgeLabel} — SurabayaSambat`;
  resultMount.replaceChildren(
    el("article", { className: "track-card track-state-card", role: "alert" }, [
      badge(badgeLabel, "review"),
      el("h2", { text: headingText }),
      el("p", { text: bodyText }),
      showRetryButton
        ? el("button", {
          type: "button",
          className: "button button-secondary",
          text: "Coba kode lain",
          onClick: () => {
            input.focus();
            input.select();
          },
        })
        : null,
    ]),
  );
}

function renderNotFound(code, message) {
  renderState(
    "Kode belum ditemukan",
    code ? `Kode #${code} tidak ditemukan` : "Masukkan kode lacak yang valid",
    message || "Periksa kembali penulisan kode dari balasan komentar Instagram SurabayaSambat (contoh: SBY-56789).",
  );
}

function mountMiniMap(container, location) {
  const hasCoords =
    location?.latitude !== null &&
    location?.latitude !== undefined &&
    location?.latitude !== "" &&
    location?.longitude !== null &&
    location?.longitude !== undefined &&
    location?.longitude !== "" &&
    Number.isFinite(Number(location.latitude)) &&
    Number.isFinite(Number(location.longitude));
  if (!hasCoords || typeof window.L === "undefined") {
    container.replaceChildren(
      el("div", { className: "track-map-empty" }, [
        el("strong", { text: location?.display_name || "Wilayah Kota Surabaya" }),
        el("span", { text: "Titik koordinat presisi belum tersedia; lokasi dicatat berdasarkan rujukan wilayah di atas." }),
      ]),
    );
    return;
  }
  const lat = Number(location.latitude);
  const lon = Number(location.longitude);
  const canvas = el("div", { className: "track-map-canvas", ariaLabel: `Peta lokasi ${location.display_name}` });
  container.replaceChildren(
    canvas,
    el("p", { className: "track-map-caption", text: `Titik rujukan penanganan: ${location.display_name}` }),
  );
  activeMap = window.L.map(canvas, { zoomControl: true, scrollWheelZoom: false }).setView([lat, lon], 15);
  window.L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  }).addTo(activeMap);
  const popupNode = el("strong", { text: location.display_name || "Lokasi Penanganan" });
  window.L.circleMarker([lat, lon], {
    radius: 10,
    color: "#0a3d3a",
    weight: 3,
    fillColor: "#c9a15a",
    fillOpacity: 0.92,
  })
    .addTo(activeMap)
    .bindPopup(popupNode)
    .openPopup();
}

function renderResult(data) {
  destroyMap();
  const code = data.tracking_code;
  const shareUrl = `${window.location.origin}/lacak/${encodeURIComponent(code)}`;
  document.title = `#${code} · ${data.status_label} — SurabayaSambat`;

  const shareButton = el("button", {
    type: "button",
    className: "button button-secondary",
    text: "Salin Link Lacak",
    onClick: () => copyText(shareUrl, `Tautan lacak #${code} disalin.`),
  });

  const copyCodeButton = el("button", {
    type: "button",
    className: "button button-quiet",
    text: "Salin Kode",
    onClick: () => copyText(`#${code}`, `Kode #${code} disalin.`),
  });

  const banner = el("header", { className: "track-status-banner" }, [
    el("div", {}, [
      el("div", { className: "track-code-row" }, [
        el("span", { className: "track-code-pill", text: `#${code}` }),
        badge(data.status_label, data.status_tone || "running"),
        data.simulation_demo ? badge("Skenario demo") : null,
        data.urgency_label ? badge(`Urgensi ${data.urgency_label}`) : null,
      ]),
      el("h2", { className: "track-status-title", text: data.summary }),
      el("p", { className: "track-status-desc", text: data.status_description }),
    ]),
    el("div", { className: "track-banner-actions" }, [shareButton, copyCodeButton]),
  ]);

  const stepper = el("div", { className: "track-stepper-wrap" }, [
    el(
      "ol",
      { className: "track-stepper", ariaLabel: "Tahapan penanganan aduan" },
      (data.steps || []).map(step =>
        el("li", { className: "track-step", dataset: { state: step.state } }, [
          el("span", {
            className: "track-step-dot",
            "aria-hidden": "true",
            text: step.state === "done" ? "✓" : String(step.index),
          }),
          el("span", { className: "track-step-label", text: step.label }),
        ]),
      ),
    ),
  ]);

  const metaItem = (label, value, full = false) =>
    el("div", { className: `track-meta-item${full ? " track-meta-item--full" : ""}` }, [
      el("span", { text: label }),
      el("strong", { text: value || "Belum tersedia" }),
    ]);

  const mapBox = el("div", { className: "track-map-box" });
  const detailGrid = el("section", { className: "track-detail-grid", ariaLabel: "Rincian aduan publik" }, [
    el("div", { className: "track-meta-list" }, [
      metaItem("Kategori Aduan", data.category_label),
      metaItem("Jenis Tindak Lanjut", data.kind_label),
      metaItem("OPD / Unit Terkait", data.opd_unit, true),
      metaItem("Lokasi Rujukan", data.location?.display_name || "Wilayah Kota Surabaya", true),
      metaItem("Dilaporkan", formatWib(data.reported_at)),
      metaItem("Ditugaskan", formatWib(data.assigned_at)),
      metaItem("Target Penyelesaian", formatWib(data.target_due_at)),
      metaItem("Pembaruan Terakhir", formatWib(data.updated_at)),
    ]),
    mapBox,
  ]);

  const timelineList = el(
    "ol",
    { className: "track-timeline" },
    (data.timeline || []).map(item =>
      el("li", { className: "track-timeline-item" }, [
        el("div", { className: "track-timeline-head" }, [
          el("strong", { text: item.title }),
          item.phase_label ? badge(item.phase_label) : null,
        ]),
        el("span", {
          className: "track-timeline-meta",
          text: `${item.actor_role} · ${formatWib(item.timestamp)}`,
        }),
        el("p", { text: item.description }),
      ]),
    ),
  );

  const evidenceContent = data.public_evidence?.length
    ? el(
        "div",
        { className: "track-evidence-grid" },
        data.public_evidence.map(ev =>
          el("a", { className: "track-evidence-card", href: ev.url, target: "_blank", rel: "noopener" }, [
            el("figure", {}, [
              el("img", { src: ev.url, alt: ev.phase_label, loading: "lazy" }),
              el("figcaption", {}, [
                el("strong", { text: ev.phase_label }),
                el("span", { text: formatWib(ev.timestamp) }),
              ]),
            ]),
          ]),
        ),
      )
    : el("div", {
        className: "track-evidence-empty",
        text: "Dokumentasi foto lapangan akan ditampilkan di sini setelah petugas mengunggah bukti dan diverifikasi oleh tim SurabayaSambat.",
      });

  const demoPhoto = data.demo_illustration;
  const illustrated = demoPhoto ? el("section", { className: "track-demo-photo" }, [
    el("h3", { className: "track-section-title", text: "Ilustrasi Kondisi Lapangan" }),
    el("a", { className: "track-evidence-card", href: demoPhoto.src, target: "_blank", rel: "noopener" }, [
      el("figure", {}, [
        el("img", { src: demoPhoto.src, alt: demoPhoto.alt }),
        el("figcaption", {}, [
          el("strong", { text: demoPhoto.title }),
          el("span", { text: "Ilustrasi AI untuk simulasi · Bukan foto lokasi yang tercantum" }),
        ]),
      ]),
    ]),
  ]) : null;

  const lowerGrid = el("section", { className: "track-lower-grid" }, [
    el("div", {}, [
      el("h3", { className: "track-section-title", text: "Linimasa Progres Penanganan" }),
      timelineList,
    ]),
    el("div", {}, [
      illustrated,
      !illustrated || data.public_evidence?.length
        ? el("h3", { className: "track-section-title", text: "Dokumentasi Lapangan Terverifikasi" }) : null,
      !illustrated || data.public_evidence?.length ? evidenceContent : null,
    ]),
  ]);

  resultMount.replaceChildren(
    el("article", { className: "track-card", dataset: { trackingCode: code } }, [
      banner,
      stepper,
      detailGrid,
      lowerGrid,
    ]),
  );

  mountMiniMap(mapBox, data.location);
}

async function lookupCode(rawCode, { pushUrl = true } = {}) {
  const normalized = normalizeCodeInput(rawCode);
  if (!normalized) {
    renderNotFound("", "Masukkan kode lacak terlebih dahulu, misalnya SBY-56789.");
    return;
  }
  input.value = normalized;
  const seq = ++lookupSequence;
  resultMount.replaceChildren(el("div", { className: "track-card track-state-card" }, [loading()]));

  const validFormat = /^SBY-\d{5}$/.test(normalized);
  if (pushUrl && validFormat && window.location.pathname !== `/lacak/${normalized}`) {
    window.history.pushState({ code: normalized }, "", `/lacak/${encodeURIComponent(normalized)}`);
  }

  try {
    const response = await fetch(`/api/public/track/${encodeURIComponent(normalized)}`, {
      headers: { Accept: "application/json" },
    });
    const payload = await response.json().catch(() => ({}));
    if (seq !== lookupSequence) return;
    if (!response.ok) {
      if (response.status === 429) {
        renderState(
          "Terlalu banyak permintaan",
          "Mohon tunggu sebentar",
          payload.detail || "Terlalu banyak permintaan pelacakan dari perangkat ini. Silakan coba lagi dalam 1 menit.",
          { showRetryButton: false },
        );
      } else if (response.status >= 500) {
        renderState(
          "Layanan sedang sibuk",
          "Gagal memuat status pelacakan",
          payload.detail || "Terjadi kendala sementara di server. Silakan coba lagi beberapa saat lagi.",
        );
      } else {
        renderNotFound(normalized, payload.detail);
      }
      return;
    }
    renderResult(payload);
  } catch {
    if (seq !== lookupSequence) return;
    renderState(
      "Koneksi terganggu",
      "Tidak dapat terhubung ke server",
      "Koneksi ke layanan pelacakan sedang terganggu. Periksa jaringan internet Anda lalu coba lagi.",
    );
  }
}

async function loadShowcase() {
  try {
    const demo = new URLSearchParams(location.search).get("demo") === "1";
    const response = await fetch(demo ? "/api/public/track?demo=1" : "/api/public/track", {
      headers: { Accept: "application/json" },
    });
    if (!response.ok) return;
    const payload = await response.json();
    const items = Array.isArray(payload.items) ? payload.items : [];
    if (!items.length) return;
    if (demo) {
      document.getElementById("track-showcase-title").textContent = "Contoh Laporan dalam Simulasi";
      showcaseSection.querySelector(".track-showcase-note").textContent =
        "Buka satu skenario untuk meninjau lokasi, linimasa status, dan ilustrasi kondisi lapangan.";
    }
    showcaseGrid.replaceChildren(
      ...items.map(item =>
        el(
          "button",
          {
            type: "button",
            className: "track-sample-btn",
            dataset: { code: item.tracking_code },
            onClick: () => {
              lookupCode(item.tracking_code, { pushUrl: true });
              resultMount.scrollIntoView({ behavior: "smooth", block: "start" });
            },
          },
          [
            item.demo_illustration ? el("img", {
              className: "track-sample-photo", src: item.demo_illustration.src, alt: "", loading: "lazy",
            }) : null,
            el("div", { className: "track-sample-top" }, [
              el("span", { className: "track-sample-code", text: `#${item.tracking_code}` }),
              badge(item.status_label, item.status_tone || "running"),
            ]),
            el("p", { className: "track-sample-summary", text: item.summary }),
            el("span", {
              className: "track-sample-meta",
              text: `${item.category_label} · ${item.location_display}`,
            }),
            item.simulation_demo ? el("span", { className: "track-sample-meta", text: "Skenario demo" }) : null,
          ],
        ),
      ),
    );
    showcaseSection.hidden = false;
  } catch {
    // Showcase is progressive enhancement only.
  }
}

form?.addEventListener("submit", event => {
  event.preventDefault();
  lookupCode(input.value, { pushUrl: true });
});

window.addEventListener("popstate", () => {
  const code = codeFromLocation();
  if (code) lookupCode(code, { pushUrl: false });
  else {
    destroyMap();
    resultMount.replaceChildren();
    input.value = "";
    document.title = "Lacak Aduan Publik — SurabayaSambat";
  }
});

loadShowcase();
const initialCode = codeFromLocation();
if (initialCode) {
  lookupCode(initialCode, { pushUrl: false });
}
