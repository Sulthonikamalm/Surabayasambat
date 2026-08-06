"""Async Apify adapter preserving the legacy Instagram/Facebook workflow."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import httpx

from app.modules.acquisition.adapters.base import (
    AcquisitionAdapter,
    AcquisitionResult,
    ExternalAttempt,
)


class ApifyInstagramAdapter(AcquisitionAdapter):
    actor_ids = {
        "instagram": "apify~instagram-scraper",
        "facebook": "apify~facebook-posts-scraper",
        "facebook_comments": "apify~facebook-comments-scraper",
    }

    def __init__(
        self,
        tokens: tuple[str, ...],
        timeout_seconds: int = 300,
        client: httpx.AsyncClient | None = None,
    ):
        self._tokens = tuple(token for token in tokens if token)
        self._timeout = timeout_seconds
        self._cursor = 0
        self._exhausted: set[int] = set()
        self._lock = asyncio.Lock()
        self._client = client
        self._owns_client = client is None

    async def _next_token(self) -> tuple[str, int] | None:
        async with self._lock:
            for _ in self._tokens:
                index = self._cursor % len(self._tokens)
                self._cursor += 1
                if index not in self._exhausted:
                    return self._tokens[index], index
        return None

    async def _request(
        self,
        *,
        actor_key: str,
        body: dict,
        item_kind: str,
    ) -> AcquisitionResult:
        if not self._tokens:
            return AcquisitionResult([], None, "unavailable", "missing_token", "No Apify token configured")
        actor_id = self.actor_ids[actor_key]
        endpoint = f"https://api.apify.com/v2/acts/{actor_id}/run-sync-get-dataset-items"
        attempts: list[ExternalAttempt] = []
        for _ in self._tokens:
            selection = await self._next_token()
            if not selection:
                break
            token, index = selection
            try:
                client = await self._get_client()
                response = await client.post(endpoint, params={"token": token}, json=body)
                if response.status_code in {402, 403}:
                    self._exhausted.add(index)
                    attempts.append(
                        ExternalAttempt(index + 1, response.status_code, "quota_exceeded", error_type="quota_exceeded")
                    )
                    continue
                if response.status_code not in {200, 201}:
                    attempts.append(
                        ExternalAttempt(index + 1, response.status_code, "error", error_type="http_error")
                    )
                    return AcquisitionResult(
                        [], index + 1, "error", "http_error",
                        f"Apify returned HTTP {response.status_code}", response.status_code,
                        tuple(attempts),
                    )
                payload = response.json()
                items = [item for item in payload if isinstance(item, dict) and "error" not in item] if isinstance(payload, list) else []
                if item_kind == "comments":
                    items = [item for item in items if _comment_text(item) is not None]
                attempts.append(ExternalAttempt(index + 1, response.status_code, "success", len(items)))
                return AcquisitionResult(
                    items, index + 1, "success", status_code=response.status_code,
                    attempts=tuple(attempts),
                )
            except httpx.TimeoutException:
                attempts.append(ExternalAttempt(index + 1, None, "timeout", error_type="timeout"))
                return AcquisitionResult(
                    [], index + 1, "timeout", "timeout", "Apify request timed out",
                    attempts=tuple(attempts),
                )
            except (httpx.HTTPError, ValueError) as exc:
                error_type = "connection_error" if isinstance(exc, httpx.ConnectError) else "invalid_response"
                attempts.append(ExternalAttempt(index + 1, None, "error", error_type=error_type))
                return AcquisitionResult(
                    [], index + 1, "error", error_type,
                    "Apify could not be reached" if error_type == "connection_error" else "Apify returned an invalid response",
                    attempts=tuple(attempts),
                )
        return AcquisitionResult(
            [], None, "unavailable", "all_tokens_exhausted",
            "All Apify tokens are exhausted", attempts=tuple(attempts),
        )

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self._timeout)
        return self._client

    async def fetch_posts(
        self,
        platform: str,
        profile_url: str,
        limit: int = 10,
        only_newer_than: str | None = None,
    ) -> AcquisitionResult:
        normalized = platform.casefold()
        if normalized == "facebook":
            return await self._request(
                actor_key="facebook",
                body={"startUrls": [{"url": profile_url}], "resultsLimit": limit},
                item_kind="posts",
            )
        body: dict = {
            "directUrls": [profile_url],
            "resultsType": "posts",
            "resultsLimit": limit,
            "addParentData": True,
        }
        if only_newer_than:
            body["onlyPostsNewerThan"] = only_newer_than
        return await self._request(actor_key="instagram", body=body, item_kind="posts")

    async def fetch_comments(
        self,
        post_url: str,
        limit: int = 100,
        platform: str = "instagram",
    ) -> AcquisitionResult:
        if platform.casefold() == "facebook":
            return await self._request(
                actor_key="facebook_comments",
                body={"startUrls": [{"url": post_url}], "resultsLimit": limit},
                item_kind="comments",
            )
        return await self._request(
            actor_key="instagram",
            body={
                "directUrls": [post_url],
                "resultsType": "comments",
                "resultsLimit": limit,
                "addParentData": True,
            },
            item_kind="comments",
        )

    async def health_check(self) -> bool:
        if not self._tokens:
            return False
        try:
            client = await self._get_client()
            response = await client.get("https://api.apify.com/v2/users/me", params={"token": self._tokens[0]}, timeout=5)
            return response.status_code == 200
        except httpx.HTTPError:
            return False

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    @property
    def token_summary(self) -> dict:
        return {
            "configured": len(self._tokens),
            "available": len(self._tokens) - len(self._exhausted),
            "token_status": [
                {"index": index + 1, "status": "exhausted" if index in self._exhausted else "active"}
                for index in range(len(self._tokens))
            ],
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }


def _comment_text(item: dict) -> object | None:
    for key in ("text", "comment", "commentText", "comment_text", "body", "content"):
        if item.get(key) is not None:
            return item[key]
    return None
