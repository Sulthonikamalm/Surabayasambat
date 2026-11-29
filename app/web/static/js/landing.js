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
    img: "/static/brand/kalimas.webp",
    alt: "Analisis Masalah dan Peta Sebaran SurabayaSambat",
    tag: "Analisis & Geospasial",
    title: "ANALISIS MASALAH & PETA SEBARAN ADUAN WARGA",
    desc: "Himpun indikasi masalah dari komentar publik, saring berdasarkan kategori, tingkat urgensi, dan kecamatan, lalu pantau sebarannya pada peta interaktif.",
  },
  {
    img: "/static/brand/tugu-pahlawan.webp",
    alt: "Verifikasi Bukti dan Penilaian Urgensi Sambat-AI",
    tag: "Sambat-AI Teraudit",
    title: "EKSTRAKSI BUKTI KOMENTAR & PENILAIAN URGENSI OTOMATIS",
    desc: "Setiap hasil klasifikasi Sambat-AI diaudit terhadap kutipan teks komentar asli dan penyebutan lokasi agar pengambil keputusan melihat bukti yang terukur.",
  },
  {
    img: "/static/brand/bungkul.webp",
    alt: "Penugasan Petugas dan Progres Lapangan SurabayaSambat",
    tag: "Koordinasi Lapangan",
    title: "PENUGASAN PETUGAS, PROGRES REAL-TIME & FOTO BUKTI",
    desc: "Superadmin menugaskan klarifikasi atau cek lapangan langsung dari temuan, memantau tenggat dan hambatan, serta memverifikasi foto bukti penyelesaian.",
  },
  {
    img: "/static/brand/kembang-jepun.webp",
    alt: "Pencocokan Kasus Berulang SurabayaSambat",
    tag: "Validasi Kasus",
    title: "PENCOCOKAN KASUS BERULANG & RIWAYAT KEPUTUSAN",
    desc: "Operator dapat menautkan komentar warga baru ke kasus terverifikasi yang relevan atau menugaskan cek ulang bila masalah kembali muncul di lokasi yang sama.",
  },
];

const CATEGORIES = {
  road: {
    tag: "Taksonomi Resmi v2",
    title: "Jalan & Transportasi",
    desc: "Mencakup laporan jalan rusak, berlubang, trotoar, jembatan, rambu lalu lintas, kemacetan, serta lampu lalu lintas bermasalah di wilayah Kota Surabaya.",
  },
  drainage: {
    tag: "Taksonomi Resmi v2",
    title: "Drainase & Banjir",
    desc: "Mencakup pengaduan banjir, genangan air hujan, selokan tersumbat, dan saluran drainase meluap untuk percepatan penanganan dinas terkait.",
  },
  waste: {
    tag: "Taksonomi Resmi v2",
    title: "Sampah & Kebersihan",
    desc: "Mencakup tumpukan sampah liar, kendala pengangkutan sampah, limbah lingkungan, pembakaran sampah, serta kebersihan kawasan permukiman.",
  },
  water: {
    tag: "Taksonomi Resmi v2",
    title: "Air & Utilitas",
    desc: "Mencakup pipa PDAM bocor, gangguan pasokan air bersih, pemadaman kelistrikan, serta kabel utilitas yang mengganggu kenyamanan warga.",
  },
  facilities: {
    tag: "Taksonomi Resmi v2",
    title: "Fasilitas Umum",
    desc: "Mencakup pemeliharaan taman kota, halte transportasi, pasar rakyat, toilet umum, fasilitas sekolah, dan sarana kesehatan puskesmas.",
  },
  admin: {
    tag: "Taksonomi Resmi v2",
    title: "Layanan Administrasi",
    desc: "Mencakup permohonan warga yang belum tertangani, kendala perizinan, dokumen kependudukan, serta pelayanan di kantor kelurahan dan kecamatan.",
  },
  order: {
    tag: "Taksonomi Resmi v2",
    title: "Ketertiban & Keamanan",
    desc: "Mencakup laporan parkir liar, pungutan liar, bangunan liar, balap liar, dan gangguan ketertiban umum di ruang publik Kota Surabaya.",
  },
  other: {
    tag: "Taksonomi Resmi v2",
    title: "Isu Kota Lainnya",
    desc: "Menampung aspirasi dan keluhan konkret warga Kota Surabaya yang memerlukan verifikasi lintas unit di luar tujuh kategori utama.",
  },
  ai: {
    tag: "Kemampuan Platform",
    title: "Analisis Sambat-AI",
    desc: "Menjalankan ekstraksi masalah terstruktur dengan audit kecocokan kutipan bukti, deteksi urgensi tinggi, dan pengamanan model cadangan secara otomatis.",
  },
  geo: {
    tag: "Kemampuan Platform",
    title: "Peta Sebaran Isu",
    desc: "Mengonversi penyebutan lokasi warga menjadi titik koordinat dan wilayah administratif 31 kecamatan untuk memetakan konsentrasi keluhan.",
  },
  dispatch: {
    tag: "Kemampuan Platform",
    title: "Penugasan Lapangan",
    desc: "Memantau status tugas mulai dari Ditugaskan, Sedang Dikerjakan, Hambatan Aktif, hingga Verifikasi Foto Bukti dan Persetujuan Akhir dalam satu alur.",
  },
  portal: {
    tag: "Akses Terkendali",
    title: "Portal Staf Terpadu",
    desc: "Sistem sesi staf berbasis peran untuk Superadmin, Operator, dan Petugas Lapangan dengan perlindungan otentikasi dan pencatatan riwayat lengkap.",
  },
};

function selectZone(zoneKey) {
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
}

let activeFeature = 0;
function selectFeature(index) {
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
}

function selectCategory(catKey) {
  const data = CATEGORIES[catKey];
  if (!data) return;
  document.querySelectorAll(".lp-medallion").forEach(btn => {
    btn.classList.toggle("is-active", btn.dataset.cat === catKey);
  });
  document.getElementById("lp-cat-detail-tag").textContent = data.tag;
  document.getElementById("lp-cat-detail-title").textContent = data.title;
  document.getElementById("lp-cat-detail-desc").textContent = data.desc;
}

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

// Wire feature spotlight
document.querySelectorAll(".lp-feature-item").forEach(btn => {
  btn.addEventListener("click", () => selectFeature(Number(btn.dataset.feature)));
});
document.getElementById("lp-feature-prev")?.addEventListener("click", () => selectFeature(activeFeature - 1));
document.getElementById("lp-feature-next")?.addEventListener("click", () => selectFeature(activeFeature + 1));

// Wire category medallions
document.querySelectorAll(".lp-medallion").forEach(btn => {
  btn.addEventListener("click", () => selectCategory(btn.dataset.cat));
});

// Wire interactive warm-sand hero search bar
const searchEntries = [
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
  const matches = searchEntries.filter(entry => entry.keywords.includes(term)).slice(0, 6);
  if (!matches.length) {
    const emptyNode = document.createElement("div");
    emptyNode.className = "lp-search-option";
    emptyNode.textContent = "Tidak ada kecocokan. Coba cari 'jalan', 'banjir', 'Gubeng', atau 'Sambat-AI'.";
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
