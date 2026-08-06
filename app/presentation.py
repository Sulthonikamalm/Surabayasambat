"""Partner-facing labels. Technical lifecycle values stay in the domain layer."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone


WORKFLOW_LABELS = {
    "UNASSIGNED": "Belum ditugaskan",
    "ASSIGNED": "Diteruskan ke unit",
    "ACKNOWLEDGED": "Diterima unit",
    "IN_PROGRESS": "Sedang ditangani",
    "RESOLVED": "Selesai",
    "CLOSED": "Ditutup",
}

FINDING_STATUS_LABELS = {
    "NEW": "Temuan baru",
    "SENT_FOR_FIELD_CHECK": "Menunggu penugasan",
    "ASSIGNED": "Diteruskan ke petugas",
    "IN_PROGRESS": "Sedang diperiksa",
    "NOT_RELEVANT": "Tidak relevan",
    "NEEDS_INFORMATION": "Informasi belum cukup",
    "MONITORING": "Dipantau",
    "MERGED": "Digabungkan",
    "DESK_VERIFIED": "Terverifikasi administratif",
    "CONFIRMED": "Terbukti di lapangan",
    "NOT_FOUND": "Tidak ditemukan",
    "INCONCLUSIVE": "Belum dapat dipastikan",
    "WRONG_LOCATION": "Lokasi tidak sesuai",
    "CANCELLED": "Tugas dibatalkan",
    "VERIFIED_CASE": "Kasus terverifikasi",
}

URGENCY_LABELS = {
    "critical": "Kritis",
    "high": "Tinggi",
    "medium": "Sedang",
    "low": "Rendah",
}

CATEGORY_LABELS = {
    "Road and Transportation": "Jalan dan transportasi",
    "Drainage and Flooding": "Drainase dan banjir",
    "Waste and Environmental Cleanliness": "Sampah dan kebersihan lingkungan",
    "Water and Utilities": "Air dan utilitas",
    "Public Facilities": "Fasilitas umum",
    "Administrative Services": "Layanan administrasi",
    "Public Order and Safety": "Ketertiban dan keamanan",
    "Other Municipal Issues": "Masalah kota lainnya",
}

FIELD_RESULT_LABELS = {
    "CONFIRMED": "Terbukti di lapangan",
    "NOT_FOUND": "Tidak ditemukan",
    "INCONCLUSIVE": "Belum dapat dipastikan",
    "WRONG_LOCATION": "Lokasi tidak sesuai",
}


def urgency_label(value: str | None) -> str:
    return URGENCY_LABELS.get((value or "").lower(), "Belum dinilai")


def category_label(value: str | None) -> str:
    return CATEGORY_LABELS.get(value or "", value or "Belum dikategorikan")


def workflow_label(value: str | None) -> str:
    return WORKFLOW_LABELS.get(value or "", value or "Belum ditugaskan")


def indonesia_time(value: datetime | None) -> str:
    if value is None:
        return "Waktu belum tersedia"
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    # WIB is intentionally fixed; the deployment is scoped to Surabaya.
    local = value.astimezone(timezone(timedelta(hours=7)))
    months = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")
    return f"{local.day} {months[local.month - 1]} {local.year}, {local.hour:02d}.{local.minute:02d} WIB"
