const ZONES = {
  pusat: {
    title: "Wilayah Surabaya Pusat",
    kecCount: "4 Kecamatan",
    kecList: "Genteng, Tegalsari, Bubutan, Simokerto",
    kelCount: "20 Kelurahan",
    kelShare: "13% dari total 153 kelurahan Surabaya",
    focus: "Jalan, Drainase & Fasilitas Publik",
    focusNote: "Prioritas kawasan pusat layanan pemerintahan, koridor utama, dan cagar budaya.",
    barClass: "lp-progress-fill--pusat",
  },
  utara: {
    title: "Wilayah Surabaya Utara",
    kecCount: "5 Kecamatan",
    kecList: "Bulak, Kenjeran, Semampir, Pabean Cantian, Krembangan",
    kelCount: "24 Kelurahan",
    kelShare: "16% dari total 153 kelurahan Surabaya",
    focus: "Drainase Pesisir, Jalan & Utilitas",
    focusNote: "Pemantauan genangan rob, kawasan pelabuhan, akses wisata pesisir, dan penerangan.",
    barClass: "lp-progress-fill--utara",
  },
  timur: {
    title: "Wilayah Surabaya Timur",
    kecCount: "7 Kecamatan",
    kecList: "Gubeng, Gunung Anyar, Sukolilo, Tambaksari, Mulyorejo, Rungkut, Tenggilis Mejoyo",
    kelCount: "38 Kelurahan",
    kelShare: "25% dari total 153 kelurahan Surabaya",
    focus: "Lalu Lintas, Saluran & Kebersihan",
    focusNote: "Koridor kampus, kawasan industri Rungkut, permukiman padat, dan akses MERR.",
    barClass: "lp-progress-fill--timur",
  },
  selatan: {
    title: "Wilayah Surabaya Selatan",
    kecCount: "8 Kecamatan",
    kecList: "Wonokromo, Wonocolo, Wiyung, Karang Pilang, Jambangan, Gayungan, Dukuh Pakis, Sawahan",
    kelCount: "42 Kelurahan",
    kelShare: "27% dari total 153 kelurahan Surabaya",
    focus: "Transportasi, Taman & Ketertiban",
    focusNote: "Gerbang selatan kota, koridor Ahmad Yani & Darmo, serta fasilitas ruang terbuka hijau.",
    barClass: "lp-progress-fill--selatan",
  },
  barat: {
    title: "Wilayah Surabaya Barat",
    kecCount: "7 Kecamatan",
    kecList: "Benowo, Pakal, Asemrowo, Sukomanunggal, Tandes, Sambikerep, Lakarsantri",
    kelCount: "29 Kelurahan",
    kelShare: "19% dari total 153 kelurahan Surabaya",
    focus: "Infrastruktur Jalan, Air & Utilitas",
    focusNote: "Pengembangan kawasan barat, akses menuju Gelora Bung Tomo, dan utilitas permukiman.",
    barClass: "lp-progress-fill--barat",
  },
};

const FEATURES = [
  {
    img: "/static/brand/real/jembatan-suroboyo.webp",
    alt: "Jembatan Suroboyo — Analisis Masalah dan Peta Sebaran SurabayaSambat",
    tag: "Analisis & Geospasial",
    title: "ANALISIS MASALAH & PETA SEBARAN ADUAN WARGA",
    desc: "Himpun indikasi masalah dari komentar publik, saring berdasarkan kategori, tingkat urgensi, dan kecamatan, lalu pantau sebarannya pada peta interaktif.",
  },
  {
    img: "/static/brand/real/tugu-pahlawan-asli.webp",
    alt: "Monumen Tugu Pahlawan — Verifikasi Bukti dan Penilaian Urgensi Sambat-AI",
    tag: "Sambat-AI Teraudit",
    title: "EKSTRAKSI BUKTI KOMENTAR & PENILAIAN URGENSI OTOMATIS",
    desc: "Setiap hasil klasifikasi Sambat-AI diaudit terhadap kutipan teks komentar asli dan penyebutan lokasi agar pengambil keputusan melihat bukti yang terukur.",
  },
  {
    img: "/static/brand/real/taman-suroboyo.webp",
    alt: "Taman Suroboyo — Penugasan Petugas dan Progres Lapangan SurabayaSambat",
    tag: "Koordinasi Lapangan",
    title: "PENUGASAN PETUGAS, PROGRES REAL-TIME & FOTO BUKTI",
    desc: "Superadmin menugaskan klarifikasi atau cek lapangan langsung dari temuan, memantau tenggat dan hambatan, serta memverifikasi foto bukti penyelesaian.",
  },
  {
    img: "/static/brand/real/jalan-tunjungan.webp",
    alt: "Jalan Tunjungan Surabaya — Pencocokan Kasus Berulang SurabayaSambat",
    tag: "Validasi Kasus",
    title: "PENCOCOKAN KASUS BERULANG & RIWAYAT KEPUTUSAN",
    desc: "Superadmin dapat menautkan komentar warga baru ke kasus terverifikasi yang relevan atau menugaskan cek ulang bila masalah kembali muncul di lokasi yang sama.",
  },
];

const CATEGORIES = {
  road: {
    title: "Jalan & Transportasi",
    desc: "Mencakup laporan jalan rusak, berlubang, trotoar, jembatan, rambu lalu lintas, kemacetan, serta lampu lalu lintas bermasalah di wilayah Kota Surabaya.",
  },
  drainage: {
    title: "Drainase & Banjir",
    desc: "Mencakup pengaduan banjir, genangan air hujan, selokan tersumbat, dan saluran drainase meluap untuk percepatan penanganan dinas terkait.",
  },
  waste: {
    title: "Sampah & Kebersihan",
    desc: "Mencakup tumpukan sampah liar, kendala pengangkutan sampah, limbah lingkungan, pembakaran sampah, serta kebersihan kawasan permukiman.",
  },
  water: {
    title: "Air & Utilitas",
    desc: "Mencakup pipa PDAM bocor, gangguan pasokan air bersih, pemadaman kelistrikan, serta kabel utilitas yang mengganggu kenyamanan warga.",
  },
  facilities: {
    title: "Fasilitas Umum",
    desc: "Mencakup pemeliharaan taman kota, halte transportasi, pasar rakyat, toilet umum, fasilitas sekolah, dan sarana kesehatan puskesmas.",
  },
  admin: {
    title: "Layanan Administrasi",
    desc: "Mencakup permohonan warga yang belum tertangani, kendala perizinan, dokumen kependudukan, serta pelayanan di kantor kelurahan dan kecamatan.",
  },
  order: {
    title: "Ketertiban & Keamanan",
    desc: "Mencakup laporan parkir liar, pungutan liar, bangunan liar, balap liar, dan gangguan ketertiban umum di ruang publik Kota Surabaya.",
  },
  other: {
    title: "Isu Kota Lainnya",
    desc: "Menampung aspirasi dan keluhan konkret warga Kota Surabaya yang memerlukan verifikasi lintas unit di luar tujuh kategori utama.",
  },
  ai: {
    title: "Analisis Sambat-AI",
    desc: "Menjalankan ekstraksi masalah terstruktur dengan audit kecocokan kutipan bukti, deteksi urgensi tinggi, dan pengamanan model cadangan secara otomatis.",
  },
  geo: {
    title: "Peta Sebaran Isu",
    desc: "Mengonversi penyebutan lokasi warga menjadi titik koordinat dan wilayah administratif 31 kecamatan untuk memetakan konsentrasi keluhan.",
  },
  dispatch: {
    title: "Penugasan Lapangan",
    desc: "Memantau status tugas mulai dari Ditugaskan, Sedang Dikerjakan, Hambatan Aktif, hingga Verifikasi Foto Bukti dan Persetujuan Akhir dalam satu alur.",
  },
  portal: {
    title: "Portal Staf Terpadu",
    desc: "Sistem sesi staf berbasis peran untuk Superadmin dan Petugas Lapangan dengan perlindungan otentikasi dan pencatatan riwayat lengkap.",
  },
};

const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function triggerSwap(node) {
  if (!node || reducedMotion) return;
  node.classList.remove("is-swapping");
  void node.offsetWidth;
  node.classList.add("is-swapping");
}

function selectZone(zoneKey, animate = true) {
  const data = ZONES[zoneKey];
  if (!data) return;
  document.querySelectorAll(".lp-zone-btn").forEach(btn => {
    const active = btn.dataset.zone === zoneKey;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  document.querySelectorAll(".lp-map-zone").forEach(zone => {
    zone.classList.toggle("is-active", zone.dataset.zone === zoneKey);
  });
  document.getElementById("lp-zone-title").textContent = data.title;
  document.getElementById("lp-zone-kec-count").textContent = data.kecCount;
  document.getElementById("lp-zone-kec-list").textContent = data.kecList;
  document.getElementById("lp-zone-kel-count").textContent = data.kelCount;
  document.getElementById("lp-zone-kel-share").textContent = data.kelShare;
  document.getElementById("lp-zone-focus").textContent = data.focus;
  document.getElementById("lp-zone-focus-note").textContent = data.focusNote;
  const bar = document.getElementById("lp-zone-kel-bar");
  bar.className = `lp-progress-fill ${data.barClass}`;
  if (animate) triggerSwap(document.getElementById("lp-map-panel"));
}

let activeFeature = 0;
function selectFeature(index, animate = true) {
  activeFeature = (index + FEATURES.length) % FEATURES.length;
  const item = FEATURES[activeFeature];
  const img = document.getElementById("lp-feature-img");
  img.src = item.img;
  img.alt = item.alt;
  document.getElementById("lp-feature-tag").textContent = item.tag;
  document.getElementById("lp-feature-title").textContent = item.title;
  document.getElementById("lp-feature-desc").textContent = item.desc;
  document.querySelectorAll(".lp-feature-item").forEach(btn => {
    const active = Number(btn.dataset.feature) === activeFeature;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  if (animate) triggerSwap(document.getElementById("lp-feature-stage"));
}

function selectCategory(catKey, animate = true) {
  const data = CATEGORIES[catKey];
  if (!data) return;
  document.querySelectorAll(".lp-medallion").forEach(btn => {
    btn.classList.toggle("is-active", btn.dataset.cat === catKey);
  });
  document.getElementById("lp-cat-detail-title").textContent = data.title;
  document.getElementById("lp-cat-detail-desc").textContent = data.desc;
  if (animate) triggerSwap(document.getElementById("lp-cat-detail"));
}

// Interactive scroll-reveal choreography & count-up stats
function animateCounter(node) {
  const target = Number(node.dataset.count);
  const suffix = node.dataset.suffix || "";
  if (!Number.isFinite(target) || reducedMotion) {
    node.textContent = `${target}${suffix}`;
    return;
  }
  const duration = 900;
  const start = performance.now();
  const tick = now => {
    const progress = Math.min(1, (now - start) / duration);
    const eased = 1 - Math.pow(1 - progress, 3);
    const value = Math.max(1, Math.round(target * eased));
    node.textContent = `${value}${suffix}`;
    if (progress < 1) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

const revealNodes = Array.from(document.querySelectorAll("[data-reveal]"));
if (!reducedMotion && "IntersectionObserver" in window && revealNodes.length) {
  document.documentElement.classList.add("lp-anim-ready");
  const revealObserver = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      entry.target.classList.add("is-visible");
      const counter = entry.target.querySelector("[data-count]");
      if (counter && !counter.dataset.counted) {
        counter.dataset.counted = "true";
        animateCounter(counter);
      }
      revealObserver.unobserve(entry.target);
    }
  }, { threshold: 0.14, rootMargin: "0px 0px -36px 0px" });

  for (const node of revealNodes) revealObserver.observe(node);
}

// Header elevation on scroll
const header = document.getElementById("lp-header");
const syncHeaderScroll = () => {
  header?.classList.toggle("is-scrolled", window.scrollY > 24);
};
window.addEventListener("scroll", syncHeaderScroll, { passive: true });
syncHeaderScroll();

// Wire map interactions
document.querySelectorAll(".lp-zone-btn").forEach(btn => {
  btn.addEventListener("click", () => selectZone(btn.dataset.zone));
});
document.querySelectorAll(".lp-map-zone").forEach(zone => {
  zone.addEventListener("click", () => selectZone(zone.dataset.zone));
  zone.addEventListener("keydown", event => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      selectZone(zone.dataset.zone);
    }
  });
});

// Wire feature explorer
document.querySelectorAll(".lp-feature-item").forEach(btn => {
  btn.addEventListener("click", () => selectFeature(Number(btn.dataset.feature)));
});
document.getElementById("lp-feature-prev")?.addEventListener("click", () => selectFeature(activeFeature - 1));
document.getElementById("lp-feature-next")?.addEventListener("click", () => selectFeature(activeFeature + 1));

// Wire category medallions
document.querySelectorAll(".lp-medallion").forEach(btn => {
  btn.addEventListener("click", () => selectCategory(btn.dataset.cat));
});

// Wire interactive quick-search bar
const searchEntries = [
  {
    label: "Lacak Progres Aduan Publik (#SBY-xxxxx)",
    hint: "Pantau status tindak lanjut aduan warga Surabaya tanpa perlu login.",
    kind: "Lacak",
    keywords: "lacak kode tracking tiket progres aduan transparansi publik sby",
    action: () => {
      window.location.href = "/lacak";
    },
  },
  ...Object.entries(CATEGORIES).map(([key, item]) => ({
    label: item.title,
    hint: item.desc,
    kind: "Kategori",
    keywords: `${item.title} ${item.desc}`.toLowerCase(),
    action: () => {
      selectCategory(key);
      document.getElementById("kategori")?.scrollIntoView({ behavior: "smooth" });
    },
  })),
  ...Object.entries(ZONES).map(([key, item]) => ({
    label: item.title,
    hint: item.kecList,
    kind: "Wilayah",
    keywords: `${item.title} ${item.kecList} ${item.focus}`.toLowerCase(),
    action: () => {
      selectZone(key);
      document.getElementById("peta-wilayah")?.scrollIntoView({ behavior: "smooth" });
    },
  })),
  ...FEATURES.map((item, idx) => ({
    label: item.title,
    hint: item.tag,
    kind: "Fitur",
    keywords: `${item.title} ${item.tag} ${item.desc}`.toLowerCase(),
    action: () => {
      selectFeature(idx);
      document.getElementById("fitur-utama")?.scrollIntoView({ behavior: "smooth" });
    },
  })),
];

const searchInput = document.getElementById("lp-search-input");
const searchResults = document.getElementById("lp-search-results");

function parseTrackingCode(raw) {
  const cleaned = String(raw || "").trim().replace(/^#/, "").trim().toUpperCase();
  const match = cleaned.match(/^(?:SBY[-\s]?)?(\d{5})$/);
  return match ? `SBY-${match[1]}` : null;
}

function closeSearch() {
  if (!searchResults || !searchInput) return;
  searchResults.hidden = true;
  searchResults.replaceChildren();
  searchInput.setAttribute("aria-expanded", "false");
}

function renderSearch(query) {
  const term = query.trim().toLowerCase();
  if (!term) {
    closeSearch();
    return;
  }
  const trackingCode = parseTrackingCode(query);
  const directTrack = trackingCode
    ? [{
      label: `Lacak Kode #${trackingCode}`,
      hint: "Buka halaman pelacakan progres aduan publik tanpa login →",
      kind: "Kode Lacak",
      action: () => {
        window.location.href = `/lacak/${encodeURIComponent(trackingCode)}`;
      },
    }]
    : [];
  const matches = [
    ...directTrack,
    ...searchEntries.filter(entry => entry.keywords.includes(term)),
  ].slice(0, 6);
  if (!matches.length) {
    const emptyNode = document.createElement("div");
    emptyNode.className = "lp-search-option";
    emptyNode.textContent = "Tidak ada kecocokan. Coba cari 'jalan', 'banjir', 'Gubeng', atau ketik kode '#SBY-56789'.";
    searchResults.replaceChildren(emptyNode);
  } else {
    searchResults.replaceChildren(...matches.map(match => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "lp-search-option";
      btn.setAttribute("role", "option");
      const copy = document.createElement("span");
      const strong = document.createElement("strong");
      strong.textContent = match.label;
      const small = document.createElement("small");
      small.textContent = match.hint.length > 72 ? `${match.hint.slice(0, 72)}…` : match.hint;
      copy.append(strong, small);
      const tag = document.createElement("span");
      tag.className = "lp-search-tag";
      tag.textContent = match.kind;
      btn.append(copy, tag);
      btn.addEventListener("click", () => {
        closeSearch();
        match.action();
      });
      return btn;
    }));
  }
  searchResults.hidden = false;
  searchInput.setAttribute("aria-expanded", "true");
}

searchInput?.addEventListener("input", () => renderSearch(searchInput.value));
searchInput?.addEventListener("keydown", event => {
  if (event.key === "Escape") closeSearch();
  if (event.key === "Enter") {
    const first = searchResults?.querySelector("button.lp-search-option");
    if (first) {
      event.preventDefault();
      first.click();
    }
  }
});
document.addEventListener("pointerdown", event => {
  if (!event.target.closest(".lp-search-wrap")) closeSearch();
});
