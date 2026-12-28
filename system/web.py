"""Safe allowlisted web shortcuts for BLACK DRANZER (GitHub, Google, YouTube)."""

from __future__ import annotations

import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import quote_plus, urlsplit

_ALLOWED_SITES: dict[str, str] = {
    "github": "https://github.com",
    "google": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "stackoverflow": "https://stackoverflow.com",
}


def resolve_safe_url(target: str) -> str | None:
    """Resolve an allowlisted shortcut or safe HTTP(S) URL; block unsafe schemes."""
    raw = (target or "").strip()
    if not raw:
        return None
    shortcut = _ALLOWED_SITES.get(raw.lower())
    if shortcut is not None:
        return shortcut
    parts = urlsplit(raw)
    if parts.scheme.lower() in ("https", "http") and parts.netloc:
        return raw
    return None


@dataclass(frozen=True)
class WebActionResult:
    ok: bool
    message: str
    url: str | None = None
    error: str | None = None


class WebLauncher:
    """Opens safe allowlisted websites or URL-encoded search queries."""

    def __init__(self, open_fn: Callable[[str], bool] = webbrowser.open) -> None:
        self._open = open_fn

    def open_site(self, site_id: str) -> WebActionResult:
        key = (site_id or "").strip().lower()
        url = _ALLOWED_SITES.get(key)
        if url is None:
            return WebActionResult(
                ok=False,
                message="Site blocked.",
                error=f"Site '{key}' is not in the approved web allowlist.",
            )
        self._open(url)
        return WebActionResult(ok=True, message=f"Opened {key.title()} in your browser.", url=url)

    def search_google(self, query: str) -> WebActionResult:
        clean = (query or "").strip()
        if not clean:
            return WebActionResult(ok=False, message="Empty query.", error="Search query cannot be empty.")
        url = f"https://www.google.com/search?q={quote_plus(clean)}"
        self._open(url)
        return WebActionResult(ok=True, message=f"Searching Google for '{clean}'.", url=url)

    def search_youtube(self, query: str) -> WebActionResult:
        clean = (query or "").strip()
        if not clean:
            return WebActionResult(ok=False, message="Empty query.", error="Search query cannot be empty.")
        url = f"https://www.youtube.com/results?search_query={quote_plus(clean)}"
        self._open(url)
        return WebActionResult(ok=True, message=f"Searching YouTube for '{clean}'.", url=url)
