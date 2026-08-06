"""Transparent relevance scoring preserved from the legacy collector."""

from __future__ import annotations

DEFAULT_KEYWORDS = (
    "banjir", "jalan rusak", "macet", "sampah", "pdam", "air mati",
    "lampu jalan", "pju", "drainase", "parkir", "trotoar", "pelayanan",
    "puskesmas", "pemkot", "dishub", "wargaku", "keluhan", "lapor",
    "tolong", "rusak", "lubang", "aduan", "jukir", "penertiban",
)


def score_post_relevance(
    caption: str,
    priority_level: int,
    comment_count: int,
    post_age_days: int,
    keywords: tuple[str, ...] = DEFAULT_KEYWORDS,
) -> dict:
    text = (caption or "").casefold()
    matched = [keyword for keyword in keywords if keyword in text]
    keyword_score = min(len(matched) * 10, 40)
    priority_score = {1: 25, 2: 15, 3: 5}.get(priority_level, 0)
    engagement_score = 20 if comment_count >= 50 else 15 if comment_count >= 20 else 10 if comment_count >= 5 else 0
    recency_score = 15 if post_age_days <= 7 else 10 if post_age_days <= 14 else 5 if post_age_days <= 30 else 0
    score = keyword_score + priority_score + engagement_score + recency_score
    label = "high" if score >= 60 else "medium" if score >= 30 else "low"
    return {
        "score": score,
        "label": label,
        "matched_keywords": matched,
        "reasons": [
            f"keyword_matches={len(matched)} (+{keyword_score})",
            f"priority_level={priority_level} (+{priority_score})",
            f"comments={comment_count} (+{engagement_score})",
            f"age_days={post_age_days} (+{recency_score})",
        ],
    }

