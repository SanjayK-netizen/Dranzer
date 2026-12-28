"""Social post prompts, platform limits, and optional official API publishing."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Literal, TypeGuard
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

SocialPlatform = Literal["linkedin", "x", "instagram", "youtube"]

PLATFORM_LIMITS: dict[SocialPlatform, int] = {
    "linkedin": 3000,
    "x": 280,
    "instagram": 2200,
    "youtube": 5000,
}

PLATFORM_LABELS: dict[SocialPlatform, str] = {
    "linkedin": "LinkedIn",
    "x": "X",
    "instagram": "Instagram",
    "youtube": "YouTube",
}

COMPOSER_URLS: dict[SocialPlatform, str] = {
    "linkedin": "https://www.linkedin.com/feed/",
    "x": "https://x.com/compose/post",
    "instagram": "https://www.instagram.com/",
    "youtube": "https://studio.youtube.com/",
}


def is_social_platform(value: object) -> TypeGuard[SocialPlatform]:
    return isinstance(value, str) and value in PLATFORM_LIMITS


def social_platform_label(platform: str) -> str:
    return PLATFORM_LABELS[platform] if is_social_platform(platform) else platform


def parse_ai_draft_response(raw: str) -> dict[str, str]:
    """Parse structured TITLE / CONTENT / HASHTAGS lines from an AI draft."""
    text = (raw or "").strip()
    if not text:
        return {"title": "", "content": "", "hashtags": ""}
    title = ""
    hashtags = ""
    content_lines: list[str] = []
    mode = ""
    for line in text.splitlines():
        upper = line.strip().upper()
        if upper.startswith("TITLE:"):
            title = line.split(":", 1)[1].strip()
            mode = "title"
        elif upper.startswith("HASHTAGS:"):
            hashtags = line.split(":", 1)[1].strip()
            mode = "hashtags"
        elif upper.startswith("CONTENT:"):
            after = line.split(":", 1)[1].strip()
            if after:
                content_lines.append(after)
            mode = "content"
        elif mode == "content" or not mode:
            content_lines.append(line)
    content = "\n".join(content_lines).strip()
    if not content:
        content = text
    return {"title": title, "content": content, "hashtags": hashtags}


def format_caption(content: str, hashtags: str = "") -> str:
    """Combine post content with normalized `#hashtag` tokens."""
    body = (content or "").strip()
    raw_tags = [tok.strip().lstrip("#").strip(",;") for tok in (hashtags or "").replace(",", " ").split()]
    tags: list[str] = []
    seen: set[str] = set()
    for tag in raw_tags:
        cleaned = "".join(ch for ch in tag if ch.isalnum() or ch == "_")
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            tags.append(f"#{cleaned}")
    if not tags:
        return body
    tag_line = " ".join(tags)
    return f"{body}\n\n{tag_line}" if body else tag_line


@dataclass(frozen=True)
class SocialPublishResult:
    """Safe result of attempting a user-confirmed social API publish."""

    ok: bool
    platform: str
    message: str
    post_url: str = ""


def build_post_prompt(
    platform: str,
    topic: str,
    tone: str,
) -> str:
    """Build a bounded prompt for a platform-specific social post."""
    if not is_social_platform(platform):
        raise ValueError(f"Unsupported social platform: {platform}")
    clean_topic = (topic or "").strip()
    if not clean_topic:
        raise ValueError("Enter a topic for the social post.")
    label = PLATFORM_LABELS[platform]
    return (
        f"Write one original {label} post about: {clean_topic}\n"
        f"Tone: {(tone or 'professional').strip() or 'professional'}.\n"
        f"Keep the complete post, including hashtags, within {PLATFORM_LIMITS[platform]} "
        "characters. Make it clear, useful, and natural for the platform. "
        "Return only the post text; do not add an explanation or markdown fences."
    )


class SocialPublisher:
    """Publish posts through optional official APIs using credentials from .env."""

    def __init__(self, *, timeout_seconds: float = 20.0) -> None:
        self.timeout_seconds = max(1.0, float(timeout_seconds))

    def can_publish(self, platform: str) -> bool:
        if platform == "x":
            return bool(os.getenv("X_ACCESS_TOKEN", "").strip())
        if platform == "linkedin":
            return all(
                os.getenv(key, "").strip()
                for key in ("LINKEDIN_ACCESS_TOKEN", "LINKEDIN_AUTHOR_URN", "LINKEDIN_VERSION")
            )
        if platform == "instagram":
            return all(
                os.getenv(key, "").strip()
                for key in ("IG_USER_ID", "IG_ACCESS_TOKEN", "IG_GRAPH_API_VERSION")
            )
        return False

    def publish(
        self,
        platform: str,
        text: str,
        *,
        image_url: str = "",
    ) -> SocialPublishResult:
        """Publish a single post; never includes access tokens in returned errors."""
        clean_text = (text or "").strip()
        if not clean_text:
            return SocialPublishResult(False, platform, "Post text cannot be empty.")
        if not is_social_platform(platform):
            return SocialPublishResult(False, platform, "Publishing is not supported for this platform.")
        if len(clean_text) > PLATFORM_LIMITS[platform]:
            return SocialPublishResult(
                False,
                platform,
                f"Post exceeds the {PLATFORM_LIMITS[platform]}-character limit.",
            )
        if not self.can_publish(platform):
            return SocialPublishResult(
                False,
                platform,
                f"Publishing is not configured for {PLATFORM_LABELS[platform]}. Add its required credentials to .env.",
            )

        try:
            if platform == "x":
                data = self._post_json(
                    "https://api.x.com/2/tweets",
                    {"text": clean_text},
                    os.environ["X_ACCESS_TOKEN"].strip(),
                )
                post_data = data.get("data")
                post_id = (
                    str(post_data.get("id", ""))
                    if isinstance(post_data, dict)
                    else ""
                )
                post_url = f"https://x.com/i/web/status/{post_id}" if post_id else ""
            elif platform == "linkedin":
                data = self._post_json(
                    "https://api.linkedin.com/rest/posts",
                    {
                        "author": os.environ["LINKEDIN_AUTHOR_URN"].strip(),
                        "commentary": clean_text,
                        "visibility": "PUBLIC",
                        "distribution": {
                            "feedDistribution": "MAIN_FEED",
                            "targetEntities": [],
                            "thirdPartyDistributionChannels": [],
                        },
                        "lifecycleState": "PUBLISHED",
                    },
                    os.environ["LINKEDIN_ACCESS_TOKEN"].strip(),
                    headers={"LinkedIn-Version": os.environ["LINKEDIN_VERSION"].strip()},
                )
                post_url = ""
                if data.get("id"):
                    post_url = f"https://www.linkedin.com/feed/update/{data['id']}"
            elif platform == "instagram":
                if not image_url.strip():
                    return SocialPublishResult(
                        False,
                        platform,
                        "Instagram API publishing requires a publicly reachable image URL.",
                    )
                image_parts = urlsplit(image_url.strip())
                if image_parts.scheme not in ("http", "https") or not image_parts.netloc:
                    return SocialPublishResult(
                        False,
                        platform,
                        "Instagram image URL must be a valid public HTTP or HTTPS URL.",
                    )
                user_id = os.environ["IG_USER_ID"].strip()
                token = os.environ["IG_ACCESS_TOKEN"].strip()
                api_version = os.environ["IG_GRAPH_API_VERSION"].strip()
                if not api_version.startswith("v") or not api_version[1:].replace(".", "").isdigit():
                    return SocialPublishResult(
                        False,
                        platform,
                        "IG_GRAPH_API_VERSION must look like v22.0.",
                    )
                container = self._post_form(
                    f"https://graph.facebook.com/{api_version}/{user_id}/media",
                    {"image_url": image_url.strip(), "caption": clean_text},
                    token,
                )
                container_id = str(container.get("id", ""))
                if not container_id:
                    return SocialPublishResult(
                        False,
                        platform,
                        "Instagram did not return a media container ID.",
                    )
                published = self._post_form(
                    f"https://graph.facebook.com/{api_version}/{user_id}/media_publish",
                    {"creation_id": container_id},
                    token,
                )
                post_url = ""
                if published.get("id"):
                    post_url = f"https://www.instagram.com/p/{published['id']}/"
            else:
                return SocialPublishResult(
                    False,
                    platform,
                    "YouTube publishing is available through YouTube Studio; direct API publishing is not configured.",
                )
        except HTTPError as exc:
            return SocialPublishResult(
                False,
                platform,
                f"{PLATFORM_LABELS[platform]} rejected the publish request (HTTP {exc.code}). Check token permissions and API settings.",
            )
        except (URLError, TimeoutError, OSError):
            return SocialPublishResult(
                False,
                platform,
                f"Could not reach the {PLATFORM_LABELS[platform]} API. Check your connection and try again.",
            )
        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            return SocialPublishResult(
                False,
                platform,
                f"{PLATFORM_LABELS[platform]} returned an unreadable response.",
            )

        return SocialPublishResult(True, platform, "Post published successfully.", post_url)

    def _post_json(
        self,
        url: str,
        payload: dict[str, object],
        token: str,
        *,
        headers: dict[str, str] | None = None,
    ) -> dict[str, object]:
        request_headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if headers:
            request_headers.update(headers)
        request = Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=request_headers,
            method="POST",
        )
        with urlopen(request, timeout=self.timeout_seconds) as response:
            body = response.read()
        decoded = json.loads(body.decode("utf-8")) if body else {}
        return decoded if isinstance(decoded, dict) else {}

    def _post_form(
        self,
        url: str,
        payload: dict[str, str],
        token: str,
    ) -> dict[str, object]:
        fields = dict(payload)
        fields["access_token"] = token
        request = Request(
            url,
            data=urlencode(fields).encode("utf-8"),
            headers={"Accept": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=self.timeout_seconds) as response:
            body = response.read()
        decoded = json.loads(body.decode("utf-8")) if body else {}
        return decoded if isinstance(decoded, dict) else {}
