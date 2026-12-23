"""Shared HTTP client with per-host politeness (rate limit + concurrency cap)."""
from __future__ import annotations

import asyncio
import re
import time
from urllib.parse import urlparse

import httpx

from .config import SETTINGS


class HostGate:
    def __init__(self, min_interval: float, concurrency: int):
        self.min_interval = min_interval
        self.sem = asyncio.Semaphore(concurrency)
        self.lock = asyncio.Lock()
        self.last = 0.0

    async def __aenter__(self):
        await self.sem.acquire()
        async with self.lock:
            wait = self.last + self.min_interval - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self.last = time.monotonic()
        return self

    async def __aexit__(self, *exc):
        self.sem.release()


_gates: dict[str, HostGate] = {}
_client: httpx.AsyncClient | None = None


# Hosts that rate-limit harder than the default pace (Shopify answers bursts with 429 "local_rate_limited").
HOST_LIMITS = {"shop.yolopark.com": (2.5, 1), "www.tfsafari.com": (2.5, 1), "tfsafari.com": (2.5, 1)}


def _gate(url: str) -> HostGate:
    host = urlparse(url).netloc.lower()
    if host not in _gates:
        interval, conc = (SETTINGS.get("host_limits") or {}).get(host) or HOST_LIMITS.get(host) or \
            (SETTINGS["min_interval_per_host_s"], SETTINGS["max_concurrency_per_host"])
        _gates[host] = HostGate(float(interval), int(conc))
    return _gates[host]


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(SETTINGS["request_timeout_s"]),
            follow_redirects=True,
            headers={
                "User-Agent": SETTINGS["user_agent"],
                "Accept-Language": "en-US,en;q=0.9,ja;q=0.8",
            },
            limits=httpx.Limits(max_connections=20),
        )
    return _client


async def close() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


class FetchError(Exception):
    pass


async def get(url: str, *, params: dict | None = None, headers: dict | None = None,
              retries: int = 2, expect_ok: bool = True) -> httpx.Response:
    """GET with the host gate, retrying on timeouts, 429 and 5xx."""
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            async with _gate(url):
                r = await client().get(url, params=params, headers=headers)
            if r.status_code == 429 or r.status_code >= 500:
                retry_after = r.headers.get("Retry-After", "")
                delay = float(retry_after) if retry_after.isdigit() else (4.0 if r.status_code == 429 else 2.0) * (attempt + 1)
                last_exc = FetchError(f"HTTP {r.status_code} from {urlparse(url).netloc}")
                await asyncio.sleep(min(delay, 15))
                continue
            if expect_ok and r.status_code >= 400:
                raise FetchError(f"HTTP {r.status_code} from {urlparse(url).netloc}")
            return r
        except (httpx.TimeoutException, httpx.TransportError) as e:
            last_exc = FetchError(f"{type(e).__name__} contacting {urlparse(url).netloc}")
            await asyncio.sleep(1.5 * (attempt + 1))
    raise last_exc or FetchError("request failed")


_META_CHARSET = re.compile(rb"""<meta[^>]+charset=["']?([a-zA-Z0-9_\-]+)""", re.I)


def _cache_path(url: str, params: dict | None):
    import hashlib
    from .config import CACHE_DIR
    key = url + "?" + "&".join(f"{k}={v}" for k, v in sorted((params or {}).items()))
    d = CACHE_DIR / "http"
    d.mkdir(parents=True, exist_ok=True)
    return d / (hashlib.sha1(key.encode("utf-8")).hexdigest() + ".html")


async def get_text(url: str, *, cache_s: float | None = None, **kw) -> str:
    """cache_s: reuse a copy saved within that many seconds (shop pages change rarely;
    repeat searches then cost nothing and don't hit the site again)."""
    if cache_s:
        p = _cache_path(url, kw.get("params"))
        try:
            if time.time() - p.stat().st_mtime < cache_s:
                return p.read_text(encoding="utf-8")
        except OSError:
            pass
        text = await _get_text(url, **kw)
        try:
            p.write_text(text, encoding="utf-8")
        except OSError:
            pass
        return text
    return await _get_text(url, **kw)


async def _get_text(url: str, **kw) -> str:
    r = await get(url, **kw)
    if "charset=" not in r.headers.get("content-type", "").lower():
        m = _META_CHARSET.search(r.content[:4096])   # old Japanese pages: Shift_JIS / EUC-JP
        if m:
            try:
                return r.content.decode(m.group(1).decode().replace("x-sjis", "shift_jis"), errors="replace")
            except LookupError:
                pass
    return r.text


async def get_json(url: str, **kw):
    return (await get(url, **kw)).json()
