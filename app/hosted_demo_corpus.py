"""Synthetic Suroboyoan / Javanese citizen complaint corpus for Vercel demo mode.

Provides 16 initial pending comments (batch 0) plus 12 full batches of 35
unique comments each (420 additional comments, 436 unique entries total) with
exact Surabaya street names, landmarks, kecamatan, and verified coordinates.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from hashlib import sha256
from typing import Any

from app.assignments import snapshot_ref

BATCH_SIZE = 35
INITIAL_PENDING_COUNT = 16
MAX_CURATED_BATCHES = 12
BASE_SIGNAL_ID = 50000
BASE_PREDICTION_ID = 70000
BASE_POST_ID = 9000

CATEGORIES: dict[str, str] = {
    "Road and Transportation": "Jalan dan transportasi",
    "Drainage and Flooding": "Drainase dan banjir",
    "Waste and Environmental Cleanliness": "Sampah dan kebersihan lingkungan",
    "Water and Utilities": "Air dan utilitas",
    "Public Facilities": "Fasilitas umum",
    "Administrative Services": "Layanan administrasi",
    "Public Order and Safety": "Ketertiban dan keamanan",
    "Other Municipal Issues": "Masalah kota lainnya",
}

URGENCY_LABELS: dict[str, str] = {
    "critical": "Kritis",
    "high": "Tinggi",
    "medium": "Sedang",
    "low": "Rendah",
}

SOURCES: list[dict[str, str]] = [
    {"key": "SRC001", "account": "@ericahyadi_"},
    {"key": "SRC002", "account": "@cakj1"},
    {"key": "SRC003", "account": "@dishubsurabaya"},
    {"key": "SRC004", "account": "@satgasviralsby"},
    {"key": "SRC005", "account": "@aslisuroboyo"},
]


@dataclass(frozen=True)
class SurabayaSpot:
    street: str
    landmark: str
    kecamatan: str
    lat: float
    lng: float


# 75 real Surabaya streets across Pusat, Selatan, Timur, Barat, and Utara.
SURABAYA_SPOTS: tuple[SurabayaSpot, ...] = (
    # Surabaya Pusat
    SurabayaSpot("Jl. Tunjungan", "ngarepe Siola", "Genteng", -7.2579, 112.7376),
    SurabayaSpot("Jl. Basuki Rahmat", "cedak Tunjungan Plaza", "Tegalsari", -7.2638, 112.7405),
    SurabayaSpot("Jl. Embong Malang", "ngarepe hotel JW Marriott", "Tegalsari", -7.2614, 112.7351),
    SurabayaSpot("Jl. Kedungdoro", "arah Pasar Kembang", "Tegalsari", -7.2654, 112.7340),
    SurabayaSpot("Jl. Bubutan", "cedak BG Junction", "Bubutan", -7.2528, 112.7332),
    SurabayaSpot("Jl. Pahlawan", "ngarepe Tugu Pahlawan", "Bubutan", -7.2462, 112.7379),
    SurabayaSpot("Jl. Genteng Kali", "cedak Taman Prestasi", "Genteng", -7.2591, 112.7429),
    SurabayaSpot("Jl. Blauran", "ngarepe Pasar Blauran", "Sawahan", -7.2598, 112.7336),
    SurabayaSpot("Jl. Walikota Mustajab", "cedak Balai Kota", "Genteng", -7.2593, 112.7475),
    SurabayaSpot("Jl. Kusuma Bangsa", "ngarepe Hi-Tech Mall", "Tambaksari", -7.2557, 112.7510),
    SurabayaSpot("Jl. Kranggan", "cedak Pasar Blauran", "Sawahan", -7.2571, 112.7322),
    SurabayaSpot("Jl. Undaan Wetan", "ngarepe RS Mata Undaan", "Genteng", -7.2526, 112.7446),
    SurabayaSpot("Jl. Pemuda", "cedak Monumen Kapal Selam", "Genteng", -7.2655, 112.7495),
    SurabayaSpot("Jl. Panglima Sudirman", "cedak Patung Karapan Sapi", "Genteng", -7.2673, 112.7427),
    SurabayaSpot("Jl. Simpang Dukuh", "sebelah kantor dinas", "Genteng", -7.2619, 112.7420),
    # Surabaya Selatan
    SurabayaSpot("Jl. Ahmad Yani", "ngarepe Royal Plaza", "Wonokromo", -7.3095, 112.7347),
    SurabayaSpot("Jl. Raya Darmo", "cedak Taman Bungkul", "Wonokromo", -7.2913, 112.7398),
    SurabayaSpot("Jl. Diponegoro", "ngarepe RS RKZ", "Wonokromo", -7.2896, 112.7351),
    SurabayaSpot("Jl. Raya Wonokromo", "cedak DTC Wonokromo", "Wonokromo", -7.3025, 112.7378),
    SurabayaSpot("Jl. Raya Jemursari", "ngarepe RS Islam Jemursari", "Wonocolo", -7.3227, 112.7418),
    SurabayaSpot("Jl. Ketintang", "cedak kampus Unesa", "Gayungan", -7.3144, 112.7290),
    SurabayaSpot("Jl. Gayungsari Barat", "cedak Masjid Al-Akbar", "Gayungan", -7.3342, 112.7176),
    SurabayaSpot("Jl. Raya Mastrip", "daerah Karangpilang", "Karangpilang", -7.3389, 112.6951),
    SurabayaSpot("Jl. Raya Wiyung", "prapatan Wiyung", "Wiyung", -7.3137, 112.6962),
    SurabayaSpot("Jl. Raya Menganti Babatan", "ngarepe SPBU Babatan", "Wiyung", -7.3134, 112.6778),
    SurabayaSpot("Jl. Jambangan Kebon Agung", "cedak Rolak Gunungsari", "Jambangan", -7.3219, 112.7131),
    SurabayaSpot("Jl. Dukuh Kupang Barat", "cedak Pasar Dukuh Kupang", "Dukuh Pakis", -7.2839, 112.7077),
    SurabayaSpot("Jl. Mayjen Sungkono", "ngarepe Ciputra World", "Dukuh Pakis", -7.2919, 112.7204),
    SurabayaSpot("Jl. Raya Gunungsari", "cedak Pasar Ikan", "Dukuh Pakis", -7.3056, 112.7168),
    SurabayaSpot("Jl. Bendul Merisi", "cedak Puskesmas Jagir", "Wonocolo", -7.3099, 112.7429),
    SurabayaSpot("Jl. Margorejo Indah", "ngarepe Plaza Marina", "Wonocolo", -7.3193, 112.7376),
    SurabayaSpot("Jl. Raya Prapen", "cedak prapatan Jemursari", "Tenggilis Mejoyo", -7.3177, 112.7530),
    SurabayaSpot("Jl. Kutisari Selatan", "cedak perlintasan SIER", "Tenggilis Mejoyo", -7.3346, 112.7478),
    SurabayaSpot("Jl. Karah Agung", "ngarepe pasar Karah", "Jambangan", -7.3121, 112.7186),
    # Surabaya Timur
    SurabayaSpot("Jl. Dr. Ir. H. Soekarno", "MERR arah Gunung Anyar", "Rungkut", -7.3292, 112.7805),
    SurabayaSpot("Jl. Kertajaya", "cedak lampu merah Dharmawangsa", "Gubeng", -7.2784, 112.7575),
    SurabayaSpot("Jl. Raya Dharmawangsa", "ngarepe RSUD Dr. Soetomo", "Gubeng", -7.2690, 112.7580),
    SurabayaSpot("Jl. Gubeng Pojok", "cedak Stasiun Gubeng Lama", "Gubeng", -7.2652, 112.7519),
    SurabayaSpot("Jl. Ngagel Jaya Selatan", "cedak Bilka Ngagel", "Gubeng", -7.2932, 112.7556),
    SurabayaSpot("Jl. Manyar Kertoarjo", "cedak kampus ITS Manyar", "Mulyorejo", -7.2810, 112.7695),
    SurabayaSpot("Jl. Arif Rahman Hakim", "cedak kampus ITATS", "Sukolilo", -7.2882, 112.7819),
    SurabayaSpot("Jl. Klampis Jaya", "ngarepe ruko Klampis", "Sukolilo", -7.2845, 112.7751),
    SurabayaSpot("Jl. Rungkut Madya", "cedak kampus UPN", "Rungkut", -7.3324, 112.7885),
    SurabayaSpot("Jl. Rungkut Industri Raya", "gerbang kawasan SIER", "Tenggilis Mejoyo", -7.3278, 112.7623),
    SurabayaSpot("Jl. Gunung Anyar Timur", "cedak akses Tol Tambak Sumur", "Gunung Anyar", -7.3412, 112.7904),
    SurabayaSpot("Jl. Kenjeran", "ngarepe Pasar Kapas Krampung", "Tambaksari", -7.2484, 112.7667),
    SurabayaSpot("Jl. Raya Mulyosari", "cedak Galaxy Mall 3", "Mulyorejo", -7.2698, 112.7884),
    SurabayaSpot("Jl. Medokan Ayu", "cedak jembatan Medokan", "Rungkut", -7.3273, 112.7958),
    SurabayaSpot("Jl. Keputih Tegal", "arah Taman Harmoni Keputih", "Sukolilo", -7.2943, 112.7995),
    SurabayaSpot("Jl. Raya Kalirungkut", "ngarepe Transmart Rungkut", "Rungkut", -7.3198, 112.7720),
    SurabayaSpot("Jl. Kedung Baruk", "cedak STIKOM Merr", "Rungkut", -7.3119, 112.7795),
    SurabayaSpot("Jl. Raya Panjang Jiwo", "cedak pertigaan Ubaya", "Tenggilis Mejoyo", -7.3125, 112.7676),
    SurabayaSpot("Jl. Pacar Keling", "cedak Puskesmas Pacar Keling", "Tambaksari", -7.2587, 112.7579),
    SurabayaSpot("Jl. Bratang Binangun", "cedak Terminal Bratang", "Gubeng", -7.2994, 112.7605),
    # Surabaya Barat
    SurabayaSpot("Jl. HR Muhammad", "cedak bundaran Satelit", "Sukomanunggal", -7.2848, 112.6997),
    SurabayaSpot("Jl. Raya Darmo Permai", "cedak pertigaan Tanjungsari", "Sukomanunggal", -7.2747, 112.6939),
    SurabayaSpot("Jl. Banyu Urip", "arah Pasar Simo", "Sawahan", -7.2683, 112.7121),
    SurabayaSpot("Jl. Manukan Tama", "cedak terminal Manukan", "Tandes", -7.2602, 112.6687),
    SurabayaSpot("Jl. Raya Lontar", "cedak Pakuwon Mall", "Sambikerep", -7.2889, 112.6754),
    SurabayaSpot("Jl. Raya Sambikerep", "cedak waduk Sambikerep", "Sambikerep", -7.2788, 112.6538),
    SurabayaSpot("Jl. Raya Benowo", "arah Stadion GBT", "Pakal", -7.2392, 112.6285),
    SurabayaSpot("Jl. Pakal Madya", "cedak Pasar Pakal", "Pakal", -7.2463, 112.6177),
    SurabayaSpot("Jl. Raya Sememi", "ngarepe RS BDH", "Benowo", -7.2484, 112.6426),
    SurabayaSpot("Jl. Raya Kandangan", "cedak perlintasan rel Kandangan", "Benowo", -7.2546, 112.6579),
    SurabayaSpot("Jl. Simo Hilir Raya", "cedak Pasar Simo", "Sukomanunggal", -7.2662, 112.7042),
    SurabayaSpot("Jl. Raya Lidah Wetan", "cedak bundaran Unesa Lidah", "Lakarsantri", -7.3029, 112.6693),
    SurabayaSpot("Jl. Raya Menganti Lakarsantri", "cedak pasar Lakarsantri", "Lakarsantri", -7.3095, 112.6462),
    # Surabaya Utara
    SurabayaSpot("Jl. Perak Timur", "cedak Pelabuhan Tanjung Perak", "Pabean Cantikan", -7.2165, 112.7351),
    SurabayaSpot("Jl. Perak Barat", "arah pintu tol Perak", "Krembangan", -7.2241, 112.7289),
    SurabayaSpot("Jl. Kembang Jepun", "cedak Kya-Kya", "Pabean Cantikan", -7.2377, 112.7424),
    SurabayaSpot("Jl. Rajawali", "cedak Jembatan Merah", "Krembangan", -7.2367, 112.7364),
    SurabayaSpot("Jl. KHM Mansyur", "cedak kawasan Ampel", "Semampir", -7.2298, 112.7429),
    SurabayaSpot("Jl. Kapasan", "ngarepe Pasar Kapasan", "Simokerto", -7.2414, 112.7478),
    SurabayaSpot("Jl. Sidotopo Wetan", "cedak perlintasan Sidotopo", "Kenjeran", -7.2325, 112.7582),
    SurabayaSpot("Jl. Pogot", "cedak pertigaan Tanah Kali Kedinding", "Kenjeran", -7.2312, 112.7662),
    SurabayaSpot("Jl. Raya Kedung Cowek", "arah Jembatan Suramadu", "Kenjeran", -7.2246, 112.7785),
    SurabayaSpot("Jl. Dupak Raya", "ngarepe Pasar Turi", "Bubutan", -7.2471, 112.7273),
    SurabayaSpot("Jl. Demak", "cedak lampu merah Dupak", "Krembangan", -7.2418, 112.7220),
    SurabayaSpot("Jl. Tambak Wedi", "cedak pantai Kenjeran", "Kenjeran", -7.2179, 112.7793),
    SurabayaSpot("Jl. Bulak Banteng Lor", "cedak puskesmas Bulak Banteng", "Kenjeran", -7.2219, 112.7634),
)

# 36 varied authentic Suroboyoan / Javanese complaint templates spanning all 8 categories.
# Placeholders: {street}, {landmark}, {kecamatan}, {duration}, {opener}
# Each tuple: (category, urgency, template, evidence_template, summary_template)
COMPLAINT_TEMPLATES: tuple[tuple[str, str, str, str, str], ...] = (
    # Road and Transportation
    (
        "Road and Transportation",
        "critical",
        "{opener} tulung dicekno {street} {landmark}, dalan e jeglongan jero tenan, wis {duration} akeh wong numpak motor kejungkel pas udan deres.",
        "dalan e jeglongan jero tenan",
        "Jalan berlubang dalam di {street} ({kecamatan}) membahayakan pengendara motor",
    ),
    (
        "Road and Transportation",
        "high",
        "{opener} aspal nang {street} {landmark} wis ambles karo ngelupas amba, nek bengi ora ketok rawan banget garai kecelakaan.",
        "aspal nang {street} {landmark} wis ambles karo ngelupas amba",
        "Aspal ambles dan mengelupas di {street}, Kec. {kecamatan}",
    ),
    (
        "Road and Transportation",
        "high",
        "{opener} lampu bangjo prapatan {street} {landmark} nge-error terus wis {duration}, ijo karo abang murub bareng garai macet dawa jam budal kerjo.",
        "lampu bangjo prapatan {street} {landmark} nge-error terus",
        "Traffic light error di persimpangan {street}, Kec. {kecamatan}",
    ),
    (
        "Road and Transportation",
        "medium",
        "{opener} marka dalan karo zebra cross nang {street} {landmark} wis luntur kabeh, wong nyebrang terutama bocah sekolah dadi angel lan rawan keserempet.",
        "marka dalan karo zebra cross nang {street} {landmark} wis luntur kabeh",
        "Marka jalan dan zebra cross pudar di {street}, Kec. {kecamatan}",
    ),
    (
        "Road and Transportation",
        "high",
        "{opener} truk muatan abot sering mlebu {street} {landmark} pas jam rame, dalan e tambah rusak bergelombang lan macet cet ora obah.",
        "dalan e tambah rusak bergelombang lan macet cet ora obah",
        "Kerusakan jalan bergelombang dan kemacetan akibat truk berat di {street}",
    ),
    (
        "Road and Transportation",
        "medium",
        "{opener} paving nang gang mlebu {street} {landmark} akeh sing mleset lan bolong, nek udan dadi licin garai sepeda motor sering kepleset.",
        "paving nang gang mlebu {street} {landmark} akeh sing mleset lan bolong",
        "Paving akses jalan di sekitar {street} ({kecamatan}) rusak dan licin",
    ),
    # Drainage and Flooding
    (
        "Drainage and Flooding",
        "critical",
        "{opener} got nang {street} {landmark} mampet total wis {duration}, udan sak jam ae banyune wis mbludak sak dhengkul mlebu teras omah warga.",
        "got nang {street} {landmark} mampet total",
        "Drainase tersumbat parah memicu banjir setinggi lutut di {street}, Kec. {kecamatan}",
    ),
    (
        "Drainage and Flooding",
        "high",
        "{opener} saluran air pinggir {street} {landmark} kebak endapan lumpur, saben udan deres banyune ngembeng suwe ora iso surut.",
        "saluran air pinggir {street} {landmark} kebak endapan lumpur",
        "Saluran drainase penuh sedimen lumpur menyebabkan genangan di {street}",
    ),
    (
        "Drainage and Flooding",
        "critical",
        "{opener} tutup gorong-gorong box culvert nang {street} {landmark} pecah lan bolong gede, mau isuk ono ban mobil kejeglong, tulung ndang ditutup.",
        "tutup gorong-gorong box culvert nang {street} {landmark} pecah lan bolong gede",
        "Tutup gorong-gorong pecah dan berlubang besar di {street}, Kec. {kecamatan}",
    ),
    (
        "Drainage and Flooding",
        "high",
        "{opener} kali cilik cedak {street} {landmark} mambu badek lan banyune mampet ketutupan enceng gondok karo sampah plastik, rawan meluap pas bengi.",
        "banyune mampet ketutupan enceng gondok karo sampah plastik",
        "Aliran saluran tersumbat sampah dan tanaman air di sekitar {street}",
    ),
    (
        "Drainage and Flooding",
        "medium",
        "{opener} avoor pinggir {street} {landmark} wis dangkal banget, njaluk tulung dikeruk sedurung musim udan tambah deres rek.",
        "avoor pinggir {street} {landmark} wis dangkal banget",
        "Saluran avoor dangkal membutuhkan pengerukan di {street}, Kec. {kecamatan}",
    ),
    # Waste and Environmental Cleanliness
    (
        "Waste and Environmental Cleanliness",
        "high",
        "{opener} nang {street} {landmark} sampah e numpuk ora diangkut wis {duration}, ambune badek poll sampek mlebu warung lan ganggu wong liwat.",
        "sampah e numpuk ora diangkut",
        "Penumpukan sampah belum terangkut menimbulkan bau menyengat di {street}",
    ),
    (
        "Waste and Environmental Cleanliness",
        "medium",
        "{opener} akeh wong buwak uwuh sembarangan nang pinggir {street} {landmark} saben bengi, padahal wis ono tulisan larangan, tulung dipasang CCTV lan diangkut.",
        "akeh wong buwak uwuh sembarangan nang pinggir {street} {landmark}",
        "Pembuangan sampah liar di tepi {street}, Kec. {kecamatan}",
    ),
    (
        "Waste and Environmental Cleanliness",
        "high",
        "{opener} TPS sementara cedak {street} {landmark} sampah e mbludak tekan bahu dalan, lalat akeh banget lan marai dalan dadi lunyu.",
        "sampah e mbludak tekan bahu dalan",
        "Sampah TPS meluber hingga bahu jalan di {street}, Kec. {kecamatan}",
    ),
    (
        "Waste and Environmental Cleanliness",
        "medium",
        "{opener} sisa potongan ranting karo bongkaran bangunan nang pinggir {street} {landmark} durung diresiki wis {duration}, marai dalan dadi sempit.",
        "sisa potongan ranting karo bongkaran bangunan nang pinggir {street} {landmark} durung diresiki",
        "Tumpukan puing dan ranting belum dibersihkan di {street}",
    ),
    (
        "Waste and Environmental Cleanliness",
        "low",
        "{opener} tempat sampah pilah nang trotoar {street} {landmark} wis rusak pecah kabeh, dadi warga bingung arep buwak sampah nang ndi.",
        "tempat sampah pilah nang trotoar {street} {landmark} wis rusak pecah kabeh",
        "Fasilitas tempat sampah trotoar rusak di {street}, Kec. {kecamatan}",
    ),
    # Water and Utilities
    (
        "Water and Utilities",
        "critical",
        "{opener} banyu PDAM daerah {street} {landmark} mati total wis {duration}, warga angel adus karo masak, tulung dicekno pipa e opo bocor.",
        "banyu PDAM daerah {street} {landmark} mati total",
        "Distribusi air PDAM mati total di kawasan {street}, Kec. {kecamatan}",
    ),
    (
        "Water and Utilities",
        "critical",
        "{opener} lampu PJU sepanjang {street} {landmark} mati total wis {duration}, peteng ndedet banget pas bengi, rawan jambret karo kecelakaan rek.",
        "lampu PJU sepanjang {street} {landmark} mati total",
        "Penerangan jalan umum (PJU) padam total di {street}, Kec. {kecamatan}",
    ),
    (
        "Water and Utilities",
        "high",
        "{opener} pipa PDAM nang pinggir {street} {landmark} bocor gede banyune nyemprot terus tekan dalan, eman-eman banyu resik kebuak percuma.",
        "pipa PDAM nang pinggir {street} {landmark} bocor gede",
        "Kebocoran pipa PDAM menggenangi ruas {street}, Kec. {kecamatan}",
    ),
    (
        "Water and Utilities",
        "critical",
        "{opener} kabel fiber optik karo kabel listrik nang {street} {landmark} semrawut mlorot ngisor banget meh nyenggol sirah wong numpak motor.",
        "kabel fiber optik karo kabel listrik nang {street} {landmark} semrawut mlorot ngisor banget",
        "Kabel utilitas menjuntai rendah membahayakan pengendara di {street}",
    ),
    (
        "Water and Utilities",
        "medium",
        "{opener} banyu PDAM nang sekitar {street} {landmark} alirane cilik banget karo rada keruh wis {duration}, bengi jam 12 lagi metu setitik.",
        "alirane cilik banget karo rada keruh",
        "Tekanan air PDAM lemah dan keruh di sekitar {street}, Kec. {kecamatan}",
    ),
    # Public Facilities
    (
        "Public Facilities",
        "high",
        "{opener} trotoar {street} {landmark} keramik e akeh sing pecah lan amblas, pejalan kaki terutama lansia sering kesandung pas bar udan.",
        "trotoar {street} {landmark} keramik e akeh sing pecah lan amblas",
        "Kerusakan keramik dan amblasnya trotoar di {street}, Kec. {kecamatan}",
    ),
    (
        "Public Facilities",
        "critical",
        "{opener} wit angsana gede nang pinggir {street} {landmark} pang e wis miring keropos meh ambruk, bahaya banget nek pas angin kenceng.",
        "pang e wis miring keropos meh ambruk",
        "Pohon besar miring dan keropos rawan tumbang di {street}, Kec. {kecamatan}",
    ),
    (
        "Public Facilities",
        "medium",
        "{opener} halte Suroboyo Bus nang {street} {landmark} atap e bocor karo bangkune rusak, penumpang podo kudanan pas ngenteni bis.",
        "halte Suroboyo Bus nang {street} {landmark} atap e bocor karo bangkune rusak",
        "Kerusakan atap bocor dan bangku halte di {street}, Kec. {kecamatan}",
    ),
    (
        "Public Facilities",
        "medium",
        "{opener} fasilitas taman lan bangku umum cedak {street} {landmark} lampu tamane mati karo ayunan bocah rantai e pedot, tulung didandani.",
        "lampu tamane mati karo ayunan bocah rantai e pedot",
        "Kerusakan lampu dan sarana bermain ruang terbuka dekat {street}",
    ),
    (
        "Public Facilities",
        "high",
        "{opener} jembatan penyeberangan cedak {street} {landmark} anak tanggane wis karatan lan lampune mati, bengi peteng wedi yen lewat kono.",
        "anak tanggane wis karatan lan lampune mati",
        "Jembatan penyeberangan berkarat dan gelap di kawasan {street}",
    ),
    # Administrative Services
    (
        "Administrative Services",
        "medium",
        "{opener} pelayanan cetak e-KTP nang kelurahan wilayah {kecamatan} cedak {street} antrene suwe tenan, jarene blangko entek terus wis bolak-balik ping telu.",
        "pelayanan cetak e-KTP nang kelurahan wilayah {kecamatan} cedak {street} antrene suwe tenan",
        "Antrean panjang dan kendala blangko cetak e-KTP di Kec. {kecamatan}",
    ),
    (
        "Administrative Services",
        "medium",
        "{opener} ngurus surat pindah karo KK nang kantor kecamatan {kecamatan} cedak {street} aplikasi online e error terus wis {duration}, mohon dibantu.",
        "aplikasi online e error terus",
        "Gangguan sistem layanan kependudukan online di Kec. {kecamatan}",
    ),
    (
        "Administrative Services",
        "low",
        "{opener} loket layanan warga nang sekitar {street} Kec. {kecamatan} jam 1 siang petugas e sering kosong, warga sing kerjo dadi angel ngurus berkas.",
        "jam 1 siang petugas e sering kosong",
        "Keterlambatan layanan loket administrasi warga di Kec. {kecamatan}",
    ),
    (
        "Administrative Services",
        "medium",
        "{opener} pendaftaran antrean Puskesmas cedak {street} Kec. {kecamatan} lewat HP sering gagal login, wong tuwo akeh sing bingung nunggu suwe.",
        "pendaftaran antrean Puskesmas cedak {street} Kec. {kecamatan} lewat HP sering gagal login",
        "Kendala sistem antrean daring Puskesmas di wilayah {kecamatan}",
    ),
    # Public Order and Safety
    (
        "Public Order and Safety",
        "high",
        "{opener} parkir liar mobil nang pinggir {street} {landmark} njupuk separo dalan, saben sore macet cet ora iso lewat, tulung ditertibno Dishub.",
        "parkir liar mobil nang pinggir {street} {landmark} njupuk separo dalan",
        "Parkir liar memakan badan jalan memicu kemacetan di {street}",
    ),
    (
        "Public Order and Safety",
        "high",
        "{opener} jukir liar nang {street} {landmark} narik tarif gak wajar sampek 10 ewu tanpa karcis resmi, warga akeh sing resah lan wedi.",
        "jukir liar nang {street} {landmark} narik tarif gak wajar",
        "Pungutan parkir liar tanpa karcis resmi meresahkan warga di {street}",
    ),
    (
        "Public Order and Safety",
        "medium",
        "{opener} lapak PKL nang trotoar {street} {landmark} nutupi jalur pejalan kaki kabeh, wong mlaku kepekso mudun nang aspal bahaya ketabrak.",
        "nutupi jalur pejalan kaki kabeh",
        "Okupasi trotoar oleh lapak PKL mengganggu pejalan kaki di {street}",
    ),
    (
        "Public Order and Safety",
        "critical",
        "{opener} balap liar knalpot brong saben malem minggu nang {street} {landmark} rame banget jam 1 bengi, ganggu warga turu lan rawan tabrakan.",
        "balap liar knalpot brong saben malem minggu nang {street} {landmark}",
        "Aksi balap liar dan knalpot brong meresahkan warga di {street}",
    ),
    # Other Municipal Issues
    (
        "Other Municipal Issues",
        "medium",
        "{opener} banyak nyamuk demam berdarah nang pemukiman cedak {street} {landmark}, wis ono telung warga opname, nyuwun jadwal fogging segera.",
        "banyak nyamuk demam berdarah nang pemukiman cedak {street} {landmark}",
        "Permintaan fogging DBD segera di permukiman sekitar {street}, Kec. {kecamatan}",
    ),
    (
        "Other Municipal Issues",
        "low",
        "{opener} spanduk karo baliho iklan kadaluarsa nang pinggir {street} {landmark} akeh sing suwek kontal-kantil kena angin, ngrusak pemandangan kota.",
        "spanduk karo baliho iklan kadaluarsa nang pinggir {street} {landmark} akeh sing suwek",
        "Penertiban spanduk dan baliho kedaluwarsa yang rusak di {street}",
    ),
)

OPENERS: tuple[str, ...] = (
    "Pak Eri,",
    "Cak,",
    "Min,",
    "Lapor Pak,",
    "Nyuwun tulung Pak,",
    "Halo @dishubsurabaya,",
    "Permisi Cak,",
    "Sambat sek rek,",
    "Tolong dibantu Pak,",
    "Wadul sitik min,",
)

DURATIONS: tuple[str, ...] = (
    "telung dino",
    "patang dino",
    "seminggu iki",
    "rong minggu",
    "wiwit wingi sore",
    "limang dino",
    "hampir sak wulan",
    "mulai wingi bengi",
)

CLOSERS: tuple[str, ...] = (
    "",
    " Suwun sanget pak.",
    " Mugo-mugo ndang dibenakno rek.",
    " Warga sekitar wis pada sambat kabeh.",
    " Mohon segera ditindaklanjuti nggih.",
    " Kasian warga sekitar sing kena dampake saben dino.",
    " Maturnuwun sakdurunge cak.",
    " Tulung diterusno nang dinas terkait.",
    " Wis suwe banget dibiarno kaya ngene.",
)

NON_COMPLAINT_TEXTS: tuple[str, ...] = (
    "Maturnuwun Pak Eri, aspal nang sekitar {street} wingi bar ditambal saiki mulus banget.",
    "Mantap Cak! Patroli sore nang {street} cepet tanggap, mugo-mugo Suroboyo tambah tertib.",
    "Alhamdulillah saluran air cedak {street} wis dikeruk petugas, udan wingi ora banjir maneh.",
    "Semangat terus tim Satgas Surabaya, kerja bakti nang {kecamatan} wingi kerasa banget hasile.",
    "Keren min infone, warga {kecamatan} siap ndukung program resik-resik kampung akhir pekan iki.",
    "Info lur, acara car free day minggu isuk cedak {street} mulai jam piro yo?",
    "Jos gandos Suroboyo! Lampu kota sepanjang {street} bengi iki katon padang lan estetik.",
    "Matur nuwun respon cepete dinas terkait nang {kecamatan}, muga-muga awet terus.",
    "Warga {kecamatan} hadir nyimak pak, sukses terus pembangunan Kota Pahlawan!",
    "Wah apik tenan penataane cedak {street}, sesuk sore pengen mlaku-mlaku karo keluarga.",
    "Sing sabar yo rek, petugas lapangan yo lagi muter ngerjakno titik-titik prioritas nang {kecamatan}.",
    "Setuju banget pak, penting banget warga melu njogo kebersihan bareng nang sekitar {street}.",
)

POST_CAPTIONS: tuple[tuple[str, str], ...] = (
    (
        "SRC001",
        "Sidak langsung pengerjaan saluran drainase dan penambalan jalan prioritas di beberapa titik Surabaya hari ini. Warga yang menemukan kendala di lingkungannya silakan tulis lokasi lengkap di kolom komentar ya rek!",
    ),
    (
        "SRC002",
        "Halo dulur Suroboyo! Sore iki kita cek langsung pelayanan warga lan kondisi fasilitas umum. Ono sambatan nang dalan utawa kampungmu? Tulis jelas nama jalan lan kecamatane nang kene.",
    ),
    (
        "SRC003",
        "Pemantauan arus lalu lintas, sinkronisasi APILL, serta penertiban parkir liar di koridor utama Surabaya. Laporkan titik kepadatan, lampu merah error, atau PJU padam beserta patokan lokasinya.",
    ),
    (
        "SRC004",
        "Tim Satgas gabungan bergerak cepat menindaklanjuti laporan masyarakat terkait pohon rawan tumbang, sampah liar, dan saluran mampet. Pantau dan laporkan titik sekitar Anda!",
    ),
    (
        "SRC005",
        "Piye kabare rek? Udan deres wingi sore ning wilayahmu aman opo ono genangan lan dalan rusak? Share kondisi terkini nang wilayahmu lengkap karo jeneng dalane ben ndang dibantu!",
    ),
)

def _anchor_for_day(day_iso: str) -> datetime:
    """Deterministic daytime UTC anchor for a given YYYY-MM-DD so refs stay stable all day."""
    year, month, day = (int(part) for part in day_iso.split("-"))
    return datetime(year, month, day, 2, 0, 0, tzinfo=timezone.utc)


def today_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _shortcode(batch_index: int, post_offset: int) -> str:
    digest = sha256(f"sby-post-{batch_index}-{post_offset}".encode()).hexdigest()
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    chars = [alphabet[int(digest[i:i + 2], 16) % len(alphabet)] for i in range(0, 22, 2)]
    return "Db" + "".join(chars[:9])


def build_batch_posts(batch_index: int, discovered_at: datetime | None = None, day_iso: str | None = None) -> list[dict[str, Any]]:
    """Build 5 realistic discovered Instagram posts for a given batch."""
    stamp = discovered_at or (_anchor_for_day(day_iso or today_iso()) + timedelta(minutes=batch_index * 18))
    posts: list[dict[str, Any]] = []
    for idx, (source_key, base_caption) in enumerate(POST_CAPTIONS):
        spot = SURABAYA_SPOTS[(batch_index * 7 + idx * 3) % len(SURABAYA_SPOTS)]
        code = _shortcode(batch_index, idx)
        post_url = f"https://www.instagram.com/p/{code}/"
        caption = f"{base_caption} (Pantauan wilayah Kec. {spot.kecamatan} & {spot.street})"
        post_id = BASE_POST_ID + batch_index * 10 + idx + 1
        post_time = stamp - timedelta(minutes=25 + idx * 18)
        posts.append({
            "id": post_id,
            "post_hash": sha256(f"post:{code}".encode()).hexdigest(),
            "platform": "instagram",
            "post_url": post_url,
            "post_shortcode": code,
            "source_keys": [source_key],
            "caption": caption,
            "relevance_label": "relevant",
            "relevance_score": 84 + ((batch_index * 5 + idx * 3) % 14),
            "comment_count": 7 if batch_index > 0 else 3,
            "post_created_at": post_time.isoformat(),
            "discovered_at": stamp.isoformat(),
            "last_checked_at": stamp.isoformat(),
        })
    return posts


def _build_entry(
    *,
    global_index: int,
    batch_index: int,
    pos_in_batch: int,
    batch_posts: list[dict[str, Any]],
    day_iso: str,
    scraped_at: datetime | None = None,
) -> dict[str, Any]:
    """Deterministically build one authentic Suroboyoan comment + AI analysis ground truth."""
    signal_id = BASE_SIGNAL_ID + global_index
    prediction_id = BASE_PREDICTION_ID + global_index
    post = batch_posts[pos_in_batch % len(batch_posts)]
    source = SOURCES[pos_in_batch % len(SOURCES)]
    spot = SURABAYA_SPOTS[(global_index * 13 + batch_index * 7) % len(SURABAYA_SPOTS)]

    # Deterministic ~83% complaints (29 of 35 per batch) and ~17% non-complaints (6 of 35).
    is_complaint = (pos_in_batch % 6) != 5

    # Daytime timestamp anchored to current day so live dashboard, map popups, and 7d/30d filters feel real.
    anchor_comment_time = _anchor_for_day(day_iso) + timedelta(minutes=(global_index * 2 + 5) % 480)
    display_scraped = scraped_at or anchor_comment_time
    display_comment = display_scraped - timedelta(minutes=4 + (pos_in_batch % 23))

    if is_complaint:
        template_idx = (global_index * 5 + (global_index // len(SURABAYA_SPOTS)) * 11 + batch_index * 3) % len(COMPLAINT_TEMPLATES)
        category, urgency, tpl, evidence_tpl, summary_tpl = COMPLAINT_TEMPLATES[template_idx]
        opener = OPENERS[(global_index * 3 + batch_index) % len(OPENERS)]
        duration = DURATIONS[(global_index * 5 + batch_index * 2) % len(DURATIONS)]
        closer = CLOSERS[(global_index + batch_index * 4) % len(CLOSERS)]
        values = {
            "opener": opener,
            "street": spot.street,
            "landmark": spot.landmark,
            "kecamatan": spot.kecamatan,
            "duration": duration,
        }
        raw_text = f"{tpl.format(**values)}{closer}"
        evidence_span = evidence_tpl.format(**values)
        # Safety invariant: evidence_span MUST be an exact substring of raw_text.
        if evidence_span not in raw_text:
            evidence_span = raw_text
        location_mention_text = spot.street if spot.street in raw_text else spot.kecamatan
        summary = summary_tpl.format(**values)
        category_label = CATEGORIES[category]
        urgency_label = URGENCY_LABELS[urgency]
        # Slight jitter (< 25m) so multiple reports on the same road do not overlap identically on the map.
        jitter_lat = (((global_index % 7) - 3) * 0.00014)
        jitter_lng = ((((global_index // 7) % 7) - 3) * 0.00014)
        location = {
            "status": "RESOLVED",
            "raw_text": location_mention_text,
            "normalized_text": spot.street.lower(),
            "display_name": f"{spot.street}, Kec. {spot.kecamatan}, Kota Surabaya",
            "latitude": round(spot.lat + jitter_lat, 6),
            "longitude": round(spot.lng + jitter_lng, 6),
            "confidence": 0.93,
            "provider": "geospatial_surabaya",
            "match_type": "street",
            "administrative_boundary": f"Kec. {spot.kecamatan}, Kota Surabaya",
        }
        location_mentions = [{"text": location_mention_text, "type": "street"}]
        evidence_spans = [evidence_span]
        grounding = {
            "score": 96,
            "label": "strong",
            "evidence_exact": True,
            "evidence_problem_specific": True,
            "location_exact": True,
            "summary_supported": True,
            "category_supported": True,
            "urgency_supported": True,
            "issues": [],
        }
    else:
        nc_ord = pos_in_batch // 6
        nc_tpl = NON_COMPLAINT_TEXTS[(nc_ord + batch_index * 5) % len(NON_COMPLAINT_TEXTS)]
        raw_text = nc_tpl.format(street=spot.street, kecamatan=spot.kecamatan)
        nc_tails = (
            "",
            " Mantap pol!",
            " Sukses terus pak!",
            " Gaspol Suroboyo!",
            " Suwun min!",
            " Sehat selalu cak!",
            " Joss tenan rek!",
            " Barakallah untuk Surabaya.",
            " Keren tenan pelayanane!",
            " Maju terus Kota Pahlawan.",
            " Semangat terus dulur!",
            " Maturnuwun infone rek!",
            " Apik tenan iki!",
        )
        raw_text = f"{raw_text}{nc_tails[(batch_index * 3 + nc_ord) % len(nc_tails)]}"
        category = None
        category_label = None
        urgency = None
        urgency_label = None
        summary = None
        location = None
        location_mentions = []
        evidence_spans = []
        grounding = {
            "score": 94,
            "label": "strong",
            "evidence_exact": True,
            "evidence_problem_specific": True,
            "location_exact": True,
            "summary_supported": True,
            "category_supported": True,
            "urgency_supported": True,
            "issues": [],
        }

    # Add subtle unique batch tag only if extended beyond curated 12 batches so raw_text remains distinct.
    if batch_index > MAX_CURATED_BATCHES:
        raw_text = f"{raw_text} (update pantauan #{batch_index})"

    signal_hash = sha256(f"demo-signal:{signal_id}:{raw_text}".encode()).hexdigest()

    # Keep deterministic daily timestamp for snapshot_ref so assignment links resolve cleanly across instances.
    stable_ts = anchor_comment_time.isoformat()
    dashboard_item: dict[str, Any] | None = None
    if is_complaint:
        dashboard_item = {
            "simulation_demo": True,
            "id": prediction_id,
            "prediction_id": prediction_id,
            "signal_id": signal_id,
            "timestamp": stable_ts,
            "comment_created_at": display_comment.isoformat(),
            "source_account": source["account"],
            "post_url": post["post_url"],
            "raw_text": raw_text,
            "summary": summary,
            "category": category,
            "category_label": category_label,
            "urgency": urgency,
            "urgency_label": urgency_label,
            "evidence_spans": evidence_spans,
            "location_mentions": location_mentions,
            "location": location,
            "is_baseline": False,
            "analysis": {
                "provider": "sahabat_ai",
                "fallback_used": False,
                "schema_valid": True,
                "prompt_version": "complaint-extraction-v3",
                "quality_state": "SAHABAT_VALID",
                "grounding": grounding,
                "created_at": display_scraped.isoformat(),
            },
        }
        dashboard_item["assignment_ref"] = snapshot_ref(dashboard_item)

    return {
        "global_index": global_index,
        "batch_index": batch_index,
        "signal_id": signal_id,
        "prediction_id": prediction_id,
        "signal_hash": signal_hash,
        "platform": "instagram",
        "source_account": source["account"],
        "post_id": post["post_shortcode"],
        "post_url": post["post_url"],
        "raw_text": raw_text,
        "comment_text": raw_text,
        "is_baseline": False,
        "is_complaint": is_complaint,
        "category": category,
        "category_label": category_label,
        "urgency": urgency,
        "urgency_label": urgency_label,
        "summary": summary,
        "evidence_spans": evidence_spans,
        "location_mentions": location_mentions,
        "location": location,
        "grounding": grounding,
        "stable_timestamp": stable_ts,
        "default_comment_at": display_comment.isoformat(),
        "default_scraped_at": display_scraped.isoformat(),
        "latency_ms": 1450 + ((global_index * 197) % 1350),
        "dashboard_item": dashboard_item,
    }


def batch_range(batch_index: int) -> tuple[int, int]:
    """Return (start_global_index, count) for batch 0 (initial) or batch >= 1."""
    if batch_index == 0:
        return (0, INITIAL_PENDING_COUNT)
    return (INITIAL_PENDING_COUNT + (batch_index - 1) * BATCH_SIZE, BATCH_SIZE)


@lru_cache(maxsize=64)
def get_batch_entries(batch_index: int, day_iso: str | None = None) -> tuple[dict[str, Any], ...]:
    """Return immutable deterministic entries for a given batch index (0, 1, 2, ...) and UTC date."""
    resolved_day = day_iso or today_iso()
    start, count = batch_range(batch_index)
    posts = build_batch_posts(batch_index, day_iso=resolved_day)
    return tuple(
        _build_entry(
            global_index=start + offset,
            batch_index=batch_index,
            pos_in_batch=offset,
            batch_posts=posts,
            day_iso=resolved_day,
        )
        for offset in range(count)
    )


def get_entries_up_to_batch(max_batch: int, day_iso: str | None = None) -> list[dict[str, Any]]:
    """Return all synthetic entries from batch 0 through max_batch (inclusive), oldest-to-newest."""
    resolved_day = day_iso or today_iso()
    entries: list[dict[str, Any]] = []
    for batch_idx in range(0, max_batch + 1):
        entries.extend(get_batch_entries(batch_idx, day_iso=resolved_day))
    return entries


@lru_cache(maxsize=4)
def _day_catalog(day_iso: str) -> dict[str, dict[str, Any]]:
    catalog: dict[str, dict[str, Any]] = {}
    for entry in get_entries_up_to_batch(MAX_CURATED_BATCHES, day_iso=day_iso):
        item = entry["dashboard_item"]
        if item is not None:
            catalog[item["assignment_ref"]] = item
    return catalog


def prebuilt_demo_catalog() -> dict[str, dict[str, Any]]:
    """Lookup table of snapshot_ref -> dashboard_item for today and yesterday (handles UTC midnight safely)."""
    now = datetime.now(timezone.utc)
    yesterday = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    today = now.strftime("%Y-%m-%d")
    merged = dict(_day_catalog(yesterday))
    merged.update(_day_catalog(today))
    return merged
