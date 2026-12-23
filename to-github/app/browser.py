"""Playwright fallback for JS-heavy pages (Bandai Hobby and Tamashii search lists).

Runs the *sync* Playwright API on one dedicated worker thread. That keeps it
independent of uvicorn's event loop (on Windows, Playwright needs a Proactor
loop to start Chromium, which the server loop isn't guaranteed to be) and
reuses one Chromium instance for the whole session.

Needs: pip install playwright && python -m playwright install chromium
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor

from .config import SETTINGS

_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="playwright")
_state: dict = {}


class PlaywrightUnavailable(Exception):
    pass


def _ensure():
    if "browser" in _state:
        return _state["browser"]
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise PlaywrightUnavailable("Playwright is not installed (pip install playwright)") from e
    pw = sync_playwright().start()
    try:
        b = pw.chromium.launch(headless=True)
    except Exception as e:
        pw.stop()
        raise PlaywrightUnavailable(f"Chromium didn't start; run: python -m playwright install chromium ({e})") from e
    _state.update(pw=pw, browser=b)
    return b


def _render_sync(url: str, wait_selector: str | None, timeout_ms: int, wait_js: str | None = None) -> str:
    b = _ensure()
    ctx = b.new_context(user_agent=SETTINGS["user_agent"], locale="ja-JP" if ".jp" in url or "tamashii" in url else "en-US")
    try:
        page = ctx.new_page()
        # Skip heavy assets: only the DOM is needed.
        page.route("**/*", lambda r: r.abort() if r.request.resource_type in ("image", "media", "font") else r.continue_())
        page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        if wait_js:
            try:
                page.wait_for_function(wait_js, timeout=min(timeout_ms, 15000))
            except Exception:
                pass
        elif wait_selector:
            try:
                page.wait_for_selector(wait_selector, timeout=min(timeout_ms, 12000))
            except Exception:
                pass   # no results is a valid outcome; return whatever rendered
        page.wait_for_timeout(600)
        return page.content()
    finally:
        ctx.close()


_CHANGED_JS = """([sel, before]) => {
  const now = [...document.querySelectorAll(sel)].map(a => a.href).join();
  return now.length > 0 && now !== before;
}"""


def _render_pages_sync(url: str, item_selector: str, page_link: str, max_pages: int, timeout_ms: int) -> list[str]:
    """Load a JS-paginated results page and click through its numbered pages."""
    b = _ensure()
    ctx = b.new_context(user_agent=SETTINGS["user_agent"])
    try:
        page = ctx.new_page()
        page.route("**/*", lambda r: r.abort() if r.request.resource_type in ("image", "media", "font") else r.continue_())
        page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        try:
            page.wait_for_selector(item_selector, timeout=12000)
        except Exception:
            return [page.content()]          # no results
        pages = [page.content()]
        for n in range(2, max_pages + 1):
            link = page.locator(page_link.format(n=n))
            if link.count() == 0:
                break
            before = page.evaluate("(sel) => [...document.querySelectorAll(sel)].map(a => a.href).join()", item_selector)
            link.first.click()
            try:
                page.wait_for_function(_CHANGED_JS, arg=[item_selector, before], timeout=10000)
            except Exception:
                break
            pages.append(page.content())
        return pages
    finally:
        ctx.close()


async def render_pages(url: str, item_selector: str, page_link: str, max_pages: int = 8,
                       timeout_ms: int = 25000) -> list[str]:
    """HTML of each results page; page_link is a CSS selector with {n} for the page number."""
    return await asyncio.get_running_loop().run_in_executor(
        _pool, _render_pages_sync, url, item_selector, page_link, max_pages, timeout_ms)


async def render(url: str, wait_selector: str | None = None, timeout_ms: int = 25000,
                 wait_js: str | None = None) -> str:
    """HTML of the page after its JavaScript has run. wait_js: a JS expression that turns
    true when the page is ready (lets "no results" pages return quickly too)."""
    return await asyncio.get_running_loop().run_in_executor(_pool, _render_sync, url, wait_selector, timeout_ms, wait_js)


def _close_sync():
    b, pw = _state.pop("browser", None), _state.pop("pw", None)
    try:
        if b:
            b.close()
    finally:
        if pw:
            pw.stop()


async def close() -> None:
    if _state:
        await asyncio.get_running_loop().run_in_executor(_pool, _close_sync)
