"""Deterministic normalization and legacy-compatible hash generation."""

from __future__ import annotations

import hashlib

from app.modules.signals.schemas import SignalIn


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalize_platform(value: str) -> str:
    normalized = (value or "unknown").strip().lower()
    return normalized if normalized else "unknown"


def make_signal_hash(signal: SignalIn) -> str:
    platform = normalize_platform(signal.platform)
    if signal.comment_id and signal.comment_id.strip():
        return sha256_text(f"{platform}|{signal.comment_id.strip()}")
    created = signal.comment_created_at.isoformat() if signal.comment_created_at else ""
    return sha256_text(
        f"{platform}|{(signal.post_url or '').strip()}|{signal.raw_text}|{created}"
    )


def source_hash(source_account: str | None) -> str | None:
    if not source_account or not source_account.strip():
        return None
    return sha256_text(source_account.strip().casefold())

