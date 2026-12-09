"""Small synchronous HTTP client with retries, per-host rate limits and a file cache."""

from __future__ import annotations

import hashlib
import json
import logging
import random
import time
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_RETRY_STATUS = {429, 500, 502, 503, 504}
_HOST_INTERVALS = {
    "api.openalex.org": 0.25,
    "api.crossref.org": 0.20,
    "export.arxiv.org": 3.0,
    "api.semanticscholar.org": 1.0,
    "api.github.com": 0.10,
    "api2.openreview.net": 0.50,
    "api.openreview.net": 0.50,
    "dblp.org": 1.0,
}


class HttpError(RuntimeError):
    """Raised when a request fails after retries."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def _ttl_seconds(value: Any, default: int = 86400) -> int:
    text = str(value or "").strip().lower()
    if not text:
        return default
    try:
        if text.endswith("d"):
            return int(float(text[:-1]) * 86400)
        if text.endswith("h"):
            return int(float(text[:-1]) * 3600)
        if text.endswith("m"):
            return int(float(text[:-1]) * 60)
        if text.endswith("s"):
            return int(float(text[:-1]))
        return int(float(text))
    except ValueError:
        return default


def _retry_after_seconds(response: httpx.Response) -> float | None:
    raw = response.headers.get("retry-after")
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        try:
            return max(0.0, parsedate_to_datetime(raw).timestamp() - time.time())
        except (TypeError, ValueError):
            return None


class HttpClient:
    def __init__(
        self,
        settings: dict[str, Any],
        *,
        cache_enabled: bool = True,
        cache_dir: Path | str | None = None,
    ) -> None:
        http_cfg = settings.get("http") or {}
        cache_cfg = settings.get("cache") or {}
        self.user_agent = str(
            http_cfg.get("user_agent")
            or "paper-crawler/0.1 (+https://github.com/ajeetkbhardwaj/paper-crawler)"
        )
        self.mailto = str(http_cfg.get("mailto") or "")
        self.timeout = float(http_cfg.get("timeout_s") or 30)
        self.max_retries = int(http_cfg.get("max_retries") or 3)
        self.cache_enabled = cache_enabled
        root = Path(cache_dir) if cache_dir else Path(str(cache_cfg.get("dir") or "data/cache"))
        self.cache_dir = root
        self._last_request: dict[str, float] = {}
        self._client = httpx.Client(
            follow_redirects=True,
            timeout=httpx.Timeout(self.timeout),
            headers={"User-Agent": self.user_agent},
        )

    def __enter__(self) -> HttpClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _cache_path(self, url: str, params: dict[str, Any] | None) -> Path:
        payload = json.dumps({"url": url, "params": params or {}}, sort_keys=True)
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        host = httpx.URL(url).host or "unknown"
        return self.cache_dir / host / f"{digest}.json"

    def _read_cache(self, path: Path, ttl: int) -> str | None:
        if not self.cache_enabled or not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if time.time() - float(payload.get("fetched_at", 0)) > ttl:
                return None
            return str(payload.get("text", ""))
        except (OSError, ValueError, TypeError):
            return None

    def _write_cache(self, path: Path, text: str, status: int) -> None:
        if not self.cache_enabled:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(
                    {"fetched_at": time.time(), "status": status, "text": text},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            tmp.replace(path)
        except OSError as exc:
            logger.warning("cache write failed for %s: %s", path, exc)

    def _rate_limit(self, url: str) -> None:
        host = httpx.URL(url).host or ""
        interval = _HOST_INTERVALS.get(host, 0.0)
        if not interval:
            return
        last = self._last_request.get(host)
        if last is not None:
            wait = interval - (time.monotonic() - last)
            if wait > 0:
                time.sleep(wait)
        self._last_request[host] = time.monotonic()

    def get_text(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        cache_ttl: int = 86400,
    ) -> str:
        cache_path = self._cache_path(url, params)
        cached = self._read_cache(cache_path, cache_ttl)
        if cached is not None:
            return cached

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            self._rate_limit(url)
            try:
                response = self._client.get(url, params=params, headers=headers)
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt >= self.max_retries:
                    break
                delay = min(30.0, (2**attempt) + random.uniform(0, 0.5))
                logger.warning("request error %s (attempt %d): %s", url, attempt + 1, exc)
                time.sleep(delay)
                continue

            if response.status_code in _RETRY_STATUS:
                last_error = HttpError(
                    f"HTTP {response.status_code} for {url}", response.status_code
                )
                if attempt >= self.max_retries:
                    break
                delay = _retry_after_seconds(response)
                if delay is None:
                    delay = min(60.0, (2**attempt) + random.uniform(0, 0.5))
                logger.warning(
                    "HTTP %s for %s (attempt %d); sleeping %.1fs",
                    response.status_code,
                    url,
                    attempt + 1,
                    delay,
                )
                time.sleep(delay)
                continue

            if response.status_code >= 400:
                raise HttpError(
                    f"HTTP {response.status_code} for {url}: {response.text[:200]}",
                    response.status_code,
                )

            self._write_cache(cache_path, response.text, response.status_code)
            return response.text

        raise HttpError(f"request failed for {url}: {last_error}")

    def get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        cache_ttl: int = 86400,
    ) -> Any:
        text = self.get_text(url, params=params, headers=headers, cache_ttl=cache_ttl)
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise HttpError(f"invalid JSON from {url}: {exc}") from exc
