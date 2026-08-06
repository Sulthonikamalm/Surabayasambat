"""Deterministic normalization reused by discovery and queue processing."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qs, urlparse


POST_URL_KEYS = ("url", "postUrl", "permalink", "displayUrl", "facebookUrl")
CAPTION_KEYS = ("caption", "text", "description", "alt")
TIMESTAMP_KEYS = ("timestamp", "createdAt", "created_at", "takenAt", "date")
SHORTCODE_KEYS = ("shortCode", "shortcode", "code")
COMMENT_COUNT_KEYS = ("commentsCount", "commentCount", "comments_count", "totalComments")
COMMENT_TEXT_KEYS = ("text", "comment", "commentText", "comment_text", "body", "content")
COMMENT_ID_KEYS = ("id", "cid", "commentId", "comment_id", "pk")


def first_value(item: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        value = item.get(key)
        if value is not None and value != "":
            return value
    return None


def parse_datetime(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, (int, float)):
        try:
            parsed = datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (ValueError, OSError, OverflowError):
            return None
    else:
        text = str(value).strip()
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def parse_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return max(0, int(float(str(value).strip())))
    except (TypeError, ValueError):
        return None


def post_shortcode(url: str | None) -> str | None:
    if not url:
        return None
    path = urlparse(url).path
    match = re.search(r"/(?:p|reel|reels|tv|posts)/([^/?#]+)", path, flags=re.IGNORECASE)
    return match.group(1) if match else None


def detect_source(value: str, explicit_platform: str | None = None) -> tuple[str, str, str]:
    """Return platform, normalized account, canonical profile URL."""

    cleaned = value.strip().rstrip("/")
    platform_hint = (explicit_platform or "").strip().casefold()
    lowered = cleaned.casefold()
    if platform_hint == "facebook" or "facebook.com" in lowered or "fb.com" in lowered:
        if "facebook.com" in lowered or "fb.com" in lowered:
            parsed = urlparse(cleaned if "://" in cleaned else f"https://{cleaned}")
            path = parsed.path.strip("/")
            if path.casefold() == "profile.php":
                account = parse_qs(parsed.query).get("id", [""])[0]
            else:
                account = path.split("/")[0] if path else ""
        else:
            account = cleaned.lstrip("@")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", account or ""):
            raise ValueError("Link atau nama halaman Facebook tidak valid")
        if account.casefold() in {"pages", "groups", "watch", "events"}:
            raise ValueError("Gunakan halaman Facebook publik, bukan halaman fitur")
        return "facebook", account, f"https://www.facebook.com/{account}/"

    if "instagram.com" in lowered:
        parsed = urlparse(cleaned if "://" in cleaned else f"https://{cleaned}")
        account = parsed.path.strip("/").split("/")[0]
    else:
        account = cleaned.lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9_.]+", account or ""):
        raise ValueError("Link profil atau username Instagram tidak valid")
    if account.casefold() in {"p", "reel", "reels", "explore", "stories", "accounts", "tv"}:
        raise ValueError("Gunakan profil Instagram, bukan link postingan")
    return "instagram", f"@{account}", f"https://www.instagram.com/{account}/"


def source_key(platform: str, account: str) -> str:
    normalized = account.lstrip("@").casefold()
    slug = re.sub(r"[^a-z0-9]+", "-", normalized).strip("-")[:40] or "source"
    digest = hashlib.sha256(f"{platform}|{normalized}".encode("utf-8")).hexdigest()[:8]
    return f"{platform[:2]}-{slug}-{digest}"


def normalize_post(item: dict[str, Any], platform: str) -> dict[str, Any] | None:
    url_value = first_value(item, POST_URL_KEYS)
    url = str(url_value).strip() if url_value else ""
    shortcode_value = first_value(item, SHORTCODE_KEYS)
    shortcode = str(shortcode_value).strip() if shortcode_value else post_shortcode(url)
    if not url and shortcode and platform == "instagram":
        url = f"https://www.instagram.com/p/{shortcode}/"
    if not url:
        return None
    caption_value = first_value(item, CAPTION_KEYS)
    timestamp_value = first_value(item, TIMESTAMP_KEYS)
    count_value = first_value(item, COMMENT_COUNT_KEYS)
    identity = shortcode or url.strip().casefold()
    return {
        "post_hash": hashlib.sha256(f"{platform}|{identity}".encode("utf-8")).hexdigest(),
        "post_url": url,
        "post_shortcode": shortcode or None,
        "caption": str(caption_value).strip() if caption_value is not None else "",
        "created_at": parse_datetime(timestamp_value),
        "comment_count": parse_int(count_value),
        "raw": item,
    }


def normalize_comment(item: dict[str, Any]) -> dict[str, Any] | None:
    text_value = first_value(item, COMMENT_TEXT_KEYS)
    if text_value is None or not str(text_value).strip():
        return None
    comment_id_value = first_value(item, COMMENT_ID_KEYS)
    timestamp_value = first_value(item, TIMESTAMP_KEYS)
    url_value = first_value(item, POST_URL_KEYS)
    return {
        "comment_id": str(comment_id_value).strip() if comment_id_value is not None else None,
        "text": str(text_value).strip(),
        "created_at": parse_datetime(timestamp_value),
        "post_url": str(url_value).strip() if url_value else None,
        "shortcode": (
            str(first_value(item, SHORTCODE_KEYS)).strip()
            if first_value(item, SHORTCODE_KEYS) is not None
            else post_shortcode(str(url_value)) if url_value else None
        ),
    }


def post_age_days(created_at: datetime | None, now: datetime | None = None) -> int:
    if created_at is None:
        return 9999
    reference = now or datetime.now(timezone.utc)
    aware = created_at if created_at.tzinfo else created_at.replace(tzinfo=timezone.utc)
    return max(0, (reference - aware.astimezone(timezone.utc)).days)
