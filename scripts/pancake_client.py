#!/usr/bin/env python3
"""
Pancake API Client (pages.fm) — Zero external pip dependencies (Python 3.9+ stdlib only).

Supports:
- Listing activated pages via User Access Token (`GET /api/v1/pages`)
- Reading Page-level data via Page Access Token (`GET /api/public_api/v1` & `/v2`):
  - Conversations (paginated via `last_conversation_id`)
  - Messages (paginated via `current_count`, 30 per batch)
  - Staff Users (`GET /pages/{page_id}/users`)
  - Tags (`GET /pages/{page_id}/tags`)
  - Staff Statistics (`GET /pages/{page_id}/statistics/users`)
- Built-in per-page rate limiting (<= 4 req/sec to stay safely below Pancake's 5 req/sec limit)
  and exponential backoff on HTTP 429 / transient errors.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


USER_API_BASE = "https://pages.fm/api/v1"
PUBLIC_API_V1 = "https://pages.fm/api/public_api/v1"
PUBLIC_API_V2 = "https://pages.fm/api/public_api/v2"


def load_dotenv(env_path: Path) -> Dict[str, str]:
    """Minimal .env parser (no python-dotenv dependency required)."""
    loaded: Dict[str, str] = {}
    if not env_path.exists():
        return loaded
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if (value.startswith('"') and value.endswith('"')) or (
            value.startswith("'") and value.endswith("'")
        ):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value
        loaded[key] = value
    return loaded


def parse_utc_iso(ts: Optional[str]) -> Optional[datetime]:
    """
    Parse Pancake API timestamps (ISO 8601 strings in UTC+0, often without offset).
    Returns timezone-aware UTC datetime.
    """
    if not ts:
        return None
    text = str(ts).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        # Handle fractional seconds with varying precision or space separator
        cleaned = text.replace(" ", "T")
        try:
            dt = datetime.fromisoformat(cleaned)
        except ValueError:
            return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class PancakeAPIError(RuntimeError):
    """Raised when Pancake returns an HTTP error or success=false payload."""


class PancakeClient:
    """Thread-safe / rate-limited HTTP client for Pancake (pages.fm)."""

    def __init__(
        self,
        user_access_token: Optional[str] = None,
        page_tokens: Optional[Dict[str, str]] = None,
        min_interval_sec: float = 0.25,
        timeout_sec: int = 30,
        max_retries: int = 4,
    ) -> None:
        self.user_access_token = (user_access_token or "").strip()
        self.page_tokens: Dict[str, str] = {
            str(k).strip(): str(v).strip()
            for k, v in (page_tokens or {}).items()
            if str(k).strip() and str(v).strip() and not str(v).startswith("PASTE_")
        }
        self.min_interval_sec = min_interval_sec
        self.timeout_sec = timeout_sec
        self.max_retries = max_retries
        self._last_call_by_bucket: Dict[str, float] = {}

    def _throttle(self, bucket: str) -> None:
        now = time.monotonic()
        last = self._last_call_by_bucket.get(bucket, 0.0)
        wait = self.min_interval_sec - (now - last)
        if wait > 0:
            time.sleep(wait)
        self._last_call_by_bucket[bucket] = time.monotonic()

    def _request(
        self,
        method: str,
        url: str,
        params: Optional[Dict[str, Any]] = None,
        bucket: str = "global",
        extra_headers: Optional[Dict[str, str]] = None,
        json_body: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        query = urllib.parse.urlencode(
            {k: v for k, v in (params or {}).items() if v is not None},
            doseq=True,
        )
        full_url = f"{url}?{query}" if query else url
        headers = {
            "Accept": "application/json",
            "User-Agent": "PK4women-Pancake-Report/1.0",
        }
        payload_bytes: Optional[bytes] = None
        if json_body is not None:
            payload_bytes = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        if extra_headers:
            headers.update(extra_headers)

        for attempt in range(1, self.max_retries + 1):
            self._throttle(bucket)
            req = urllib.request.Request(
                full_url,
                data=payload_bytes,
                method=method.upper(),
                headers=headers,
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                    data = json.loads(raw) if raw else {}
                    if isinstance(data, dict) and data.get("success") is False:
                        err_code = data.get("error_code") or data.get("code")
                        msg = data.get("message") or data.get("error") or str(data)
                        raise PancakeAPIError(f"Pancake API error ({err_code}): {msg}")
                    return data
            except urllib.error.HTTPError as exc:
                body = ""
                try:
                    body = exc.read().decode("utf-8", errors="replace")[:300]
                except Exception:
                    pass
                if exc.code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                    backoff = min(8.0, (1.5**attempt) + 0.5)
                    time.sleep(backoff)
                    continue
                raise PancakeAPIError(f"HTTP {exc.code} on {url}: {body}") from exc
            except urllib.error.URLError as exc:
                if attempt < self.max_retries:
                    time.sleep(1.5 * attempt)
                    continue
                raise PancakeAPIError(f"Network error on {url}: {exc}") from exc

        raise PancakeAPIError(f"Exceeded max retries on {url}")

    # ------------------------------------------------------------------
    # Account-level endpoints (User Access Token)
    # ------------------------------------------------------------------
    def list_pages(self) -> List[Dict[str, Any]]:
        """List all activated pages managed by the Pancake user account."""
        if not self.user_access_token:
            raise PancakeAPIError(
                "Thiếu PANCAKE_ACCESS_TOKEN để liệt kê danh sách Page."
            )
        # Try Authorization Bearer first (compatible with proxy-swapped HTTP secrets),
        # then fall back to query param ?access_token= for direct local execution.
        try:
            data = self._request(
                "GET",
                f"{USER_API_BASE}/pages",
                bucket="user",
                extra_headers={"Authorization": f"Bearer {self.user_access_token}"},
            )
        except PancakeAPIError:
            data = self._request(
                "GET",
                f"{USER_API_BASE}/pages",
                params={"access_token": self.user_access_token},
                bucket="user",
            )
        pages: List[Dict[str, Any]] = []
        categorized = data.get("categorized")
        if isinstance(categorized, dict):
            activated = categorized.get("activated") or []
            if isinstance(activated, list):
                pages.extend(activated)
        if not pages and isinstance(data.get("pages"), list):
            pages = data["pages"]
        # Automatically load any existing page_access_token returned by Pancake (in memory only)
        for p in pages:
            if not isinstance(p, dict):
                continue
            pid = str(p.get("id") or "")
            settings = p.get("settings") or {}
            pat = (settings.get("page_access_token") if isinstance(settings, dict) else None) or p.get("page_access_token")
            if pid and pat and pid not in self.page_tokens:
                self.page_tokens[pid] = str(pat)
        return pages

    def generate_page_access_token(self, page_id: str) -> str:
        """
        Generate a new page_access_token via User Access Token.
        WARNING: Invalidates any previous page_access_token for this page!
        """
        if not self.user_access_token:
            raise PancakeAPIError("Thiếu PANCAKE_ACCESS_TOKEN.")
        data = self._request(
            "POST",
            f"{USER_API_BASE}/pages/{page_id}/generate_page_access_token",
            params={"access_token": self.user_access_token},
            bucket="user",
        )
        token = data.get("page_access_token") or data.get("access_token")
        if not token:
            raise PancakeAPIError(
                f"Không nhận được page_access_token cho page {page_id}: {data}"
            )
        self.page_tokens[str(page_id)] = str(token)
        return str(token)

    def _require_page_token(self, page_id: str) -> str:
        token = self.page_tokens.get(str(page_id))
        if not token:
            raise PancakeAPIError(
                f"Chưa có page_access_token cho page_id={page_id}. "
                "Hãy thêm vào PANCAKE_PAGE_TOKENS_JSON trong file .env "
                "(hoặc chạy kèm --generate-tokens nếu muốn tạo mới)."
            )
        return token

    def _user_request(
        self,
        method: str,
        url: str,
        params: Optional[Dict[str, Any]] = None,
        bucket: str = "user",
        json_body: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Request an account/user-level Pancake endpoint via Bearer token with ?access_token= fallback."""
        if not self.user_access_token:
            raise PancakeAPIError("Thiếu PANCAKE_ACCESS_TOKEN để gọi Pancake User API.")
        try:
            return self._request(
                method,
                url,
                params=params,
                bucket=bucket,
                extra_headers={"Authorization": f"Bearer {self.user_access_token}"},
                json_body=json_body,
            )
        except PancakeAPIError:
            fallback_params = dict(params or {})
            fallback_params["access_token"] = self.user_access_token
            return self._request(
                method,
                url,
                params=fallback_params,
                bucket=bucket,
                json_body=json_body,
            )

    # ------------------------------------------------------------------
    # Page-level endpoints (Page Access Token, with User API fallback for TikTok etc.)
    # ------------------------------------------------------------------
    def get_users(self, page_id: str) -> List[Dict[str, Any]]:
        if str(page_id) not in self.page_tokens:
            if not self.user_access_token:
                raise PancakeAPIError(f"Chưa có page_access_token cho page_id={page_id}.")
            try:
                data = self._user_request(
                    "GET",
                    f"{USER_API_BASE}/pages/{page_id}/users",
                    bucket=f"user:{page_id}",
                )
                users = data.get("users") or data.get("data") or []
                return users if isinstance(users, list) else []
            except PancakeAPIError:
                return []
        token = self._require_page_token(page_id)
        data = self._request(
            "GET",
            f"{PUBLIC_API_V1}/pages/{page_id}/users",
            params={"page_access_token": token},
            bucket=f"page:{page_id}",
        )
        users = data.get("users") or data.get("data") or []
        return users if isinstance(users, list) else []

    def get_tags(self, page_id: str) -> List[Dict[str, Any]]:
        if str(page_id) not in self.page_tokens:
            if not self.user_access_token:
                raise PancakeAPIError(f"Chưa có page_access_token cho page_id={page_id}.")
            try:
                data = self._user_request(
                    "GET",
                    f"{USER_API_BASE}/pages/{page_id}/tags",
                    bucket=f"user:{page_id}",
                )
                tags = data.get("tags") or data.get("data") or []
                return tags if isinstance(tags, list) else []
            except PancakeAPIError:
                return []
        token = self._require_page_token(page_id)
        data = self._request(
            "GET",
            f"{PUBLIC_API_V1}/pages/{page_id}/tags",
            params={"page_access_token": token},
            bucket=f"page:{page_id}",
        )
        tags = data.get("tags") or data.get("data") or []
        return tags if isinstance(tags, list) else []

    def get_conversations(
        self,
        page_id: str,
        since_ts: int,
        until_ts: int,
        conv_type: Optional[str] = None,
        max_pages: int = 50,
    ) -> List[Dict[str, Any]]:
        """
        Fetch conversations active within [since_ts, until_ts] (Unix UTC seconds).
        Uses public_api/v2 (with page_access_token) when available, or falls back to
        User API v1 (/api/v1/pages/{page_id}/conversations) for channels without
        page_access_token such as TikTok Business Messaging.
        """
        if str(page_id) not in self.page_tokens and self.user_access_token:
            results: List[Dict[str, Any]] = []
            seen_ids = set()
            current_count = 0
            since_dt = datetime.fromtimestamp(since_ts, tz=timezone.utc)

            for _ in range(max_pages):
                params: Dict[str, Any] = {
                    "unread_first": "false",
                    "current_count": current_count,
                }
                if conv_type:
                    params["type"] = conv_type
                data = self._user_request(
                    "GET",
                    f"{USER_API_BASE}/pages/{page_id}/conversations",
                    params=params,
                    bucket=f"user:{page_id}",
                )
                batch = data.get("conversations") or data.get("data") or []
                if not isinstance(batch, list) or not batch:
                    break

                oldest_dt: Optional[datetime] = None
                added = 0
                for conv in batch:
                    cid = str(conv.get("id") or "")
                    if not cid or cid in seen_ids:
                        continue
                    seen_ids.add(cid)
                    dt_upd = parse_utc_iso(conv.get("updated_at"))
                    if dt_upd and (oldest_dt is None or dt_upd < oldest_dt):
                        oldest_dt = dt_upd
                    # Keep any conversation updated on or after since_dt (analyzer filters exact day)
                    if dt_upd is None or dt_upd >= since_dt:
                        if conv_type and str(conv.get("type") or "").upper() != conv_type.upper():
                            continue
                        results.append(conv)
                        added += 1

                current_count += len(batch)
                if len(batch) < 30:
                    break
                if oldest_dt and oldest_dt < since_dt:
                    break

            return results

        token = self._require_page_token(page_id)
        results = []
        seen_ids = set()
        last_conversation_id: Optional[str] = None

        for _ in range(max_pages):
            params = {
                "page_access_token": token,
                "since": since_ts,
                "until": until_ts,
                "order_by": "updated_at",
            }
            if conv_type:
                params["type"] = conv_type
            if last_conversation_id:
                params["last_conversation_id"] = last_conversation_id

            try:
                data = self._request(
                    "GET",
                    f"{PUBLIC_API_V2}/pages/{page_id}/conversations",
                    params=params,
                    bucket=f"page:{page_id}",
                )
            except PancakeAPIError:
                data = self._request(
                    "GET",
                    f"{PUBLIC_API_V1}/pages/{page_id}/conversations",
                    params=params,
                    bucket=f"page:{page_id}",
                )

            batch = data.get("conversations") or data.get("data") or []
            if not isinstance(batch, list) or not batch:
                break

            added = 0
            for conv in batch:
                cid = str(conv.get("id") or "")
                if not cid or cid in seen_ids:
                    continue
                seen_ids.add(cid)
                results.append(conv)
                added += 1

            if added == 0 or len(batch) < 30:
                break
            last_conversation_id = str(batch[-1].get("id") or "")
            if not last_conversation_id:
                break

        return results

    def get_messages(
        self,
        page_id: str,
        conversation_id: str,
        since_utc: Optional[datetime] = None,
        max_batches: int = 12,
        customer_id: Optional[str] = None,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """
        Fetch messages for a conversation (Pancake returns newest-first in batches of 30).
        Stops paginating early once messages older than `since_utc` are reached.
        Returns (messages_chronological_asc, extra_meta).
        """
        use_user_api = str(page_id) not in self.page_tokens and bool(self.user_access_token)
        token = "" if use_user_api else self._require_page_token(page_id)
        collected: List[Dict[str, Any]] = []
        seen_ids = set()
        extra_meta: Dict[str, Any] = {}
        current_count = 0

        for _ in range(max_batches):
            if use_user_api:
                params: Dict[str, Any] = {"current_count": current_count}
                if customer_id:
                    params["customer_id"] = customer_id
                data = self._user_request(
                    "GET",
                    f"{USER_API_BASE}/pages/{page_id}/conversations/{conversation_id}/messages",
                    params=params,
                    bucket=f"user:{page_id}",
                )
            else:
                params = {"page_access_token": token}
                if current_count > 0:
                    params["current_count"] = current_count
                data = self._request(
                    "GET",
                    f"{PUBLIC_API_V1}/pages/{page_id}/conversations/{conversation_id}/messages",
                    params=params,
                    bucket=f"page:{page_id}",
                )

            if not extra_meta and isinstance(data, dict):
                extra_meta = {
                    k: v for k, v in data.items() if k not in ("messages", "data")
                }

            batch = data.get("messages") or data.get("data") or []
            if not isinstance(batch, list) or not batch:
                break

            oldest_dt_in_batch: Optional[datetime] = None
            new_items = 0
            for msg in batch:
                mid = str(msg.get("id") or f"{msg.get('inserted_at')}_{len(collected)}")
                if mid in seen_ids:
                    continue
                seen_ids.add(mid)
                collected.append(msg)
                new_items += 1
                mdt = parse_utc_iso(msg.get("inserted_at"))
                if mdt and (oldest_dt_in_batch is None or mdt < oldest_dt_in_batch):
                    oldest_dt_in_batch = mdt

            current_count += len(batch)
            if new_items == 0 or len(batch) < 25:
                break
            if since_utc and oldest_dt_in_batch and oldest_dt_in_batch < since_utc:
                break

        # Sort ascending by timestamp (oldest -> newest)
        collected.sort(
            key=lambda m: (
                parse_utc_iso(m.get("inserted_at"))
                or datetime.min.replace(tzinfo=timezone.utc)
            )
        )
        return collected, extra_meta

    def get_user_statistics(
        self, page_id: str, date_range: str
    ) -> Dict[str, Any]:
        """
        Optional cross-check endpoint (`date_range` in local page timezone, e.g.
        '10/12/2026 00:00:00 - 10/12/2026 23:59:59').
        """
        token = self._require_page_token(page_id)
        try:
            return self._request(
                "GET",
                f"{PUBLIC_API_V1}/pages/{page_id}/statistics/users",
                params={
                    "page_access_token": token,
                    "date_range": date_range,
                },
                bucket=f"page:{page_id}",
            )
        except PancakeAPIError:
            return {}

    def send_message(
        self,
        page_id: str,
        conversation_id: str,
        message: str,
        action: str = "reply_inbox",
    ) -> Dict[str, Any]:
        """Send a text message to a Pancake conversation (Facebook inbox or Zalo user/group)."""
        token = self._require_page_token(page_id)
        return self._request(
            "POST",
            f"{PUBLIC_API_V1}/pages/{page_id}/conversations/{conversation_id}/messages",
            params={"page_access_token": token},
            json_body={"action": action, "message": message},
            bucket=f"page:{page_id}",
        )

