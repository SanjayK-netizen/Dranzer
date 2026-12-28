"""Secure application configuration for BLACK DRANZER.

Reads environment variables from a local `.env` file without ever overwriting
it or exposing raw API keys in logs, representations, or error messages.

Supports two AI providers:
- **NVIDIA NIM** (OpenAI-compatible endpoint, default model
  `nvidia/nemotron-3.5-super-vl-120b-a12b`)
- **Google Gemini** (`google-genai` SDK, with automatic 404 model fallback)
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV_PATH = PROJECT_ROOT / ".env"

DEFAULT_NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
DEFAULT_NVIDIA_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"
NVIDIA_MODELS: tuple[str, ...] = (
    "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "nvidia/llama-3.3-nemotron-super-49b-v1",
    "meta/llama-3.3-70b-instruct",
)

DEFAULT_MODEL = "gemini-2.5-flash"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_FALLBACK_MODELS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3-flash-preview",
    "gemini-2.5-flash",
)
AVAILABLE_MODELS: tuple[str, ...] = NVIDIA_MODELS + GEMINI_FALLBACK_MODELS

DEFAULT_TTS_VOICE = "en-GB-RyanNeural"
AVAILABLE_TTS_VOICES: tuple[tuple[str, str], ...] = (
    ("en-GB-RyanNeural", "JARVIS British Male (Edge Neural)"),
    ("en-GB-SoniaNeural", "British Female (Edge Neural)"),
    ("en-US-AndrewNeural", "US Male Natural (Edge Neural)"),
    ("sapi5", "Offline Windows SAPI5 (pyttsx3)"),
)

_PLACEHOLDER_KEYS = {
    "",
    "your_gemini_api_key_here",
    "your_nvidia_api_key_here",
    "your_api_key_here",
    "changeme",
}

_VALID_PROVIDERS = ("auto", "nvidia", "gemini")


def mask_secret(secret: str | None) -> str:
    """Return a safe, masked representation of a secret string."""
    if not secret:
        return "<not set>"
    stripped = secret.strip()
    if stripped.lower() in _PLACEHOLDER_KEYS:
        return "<placeholder>"
    if len(stripped) <= 8:
        return "****"
    return f"{stripped[:4]}...{stripped[-4:]}"


def sanitize_text(text: str, *secrets: str | None) -> str:
    """Remove any accidental occurrence of secrets from text or error messages."""
    cleaned = text
    for secret in secrets:
        if secret and secret.strip():
            cleaned = cleaned.replace(secret.strip(), "[REDACTED]")
    return cleaned


def _parse_float(raw: str | None, default: float, min_val: float, max_val: float) -> float:
    if raw is None or raw.strip() == "":
        return default
    try:
        value = float(raw.strip())
    except ValueError:
        return default
    return max(min_val, min(max_val, value))


def _parse_int(raw: str | None, default: int, min_val: int, max_val: int) -> int:
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    return max(min_val, min(max_val, value))


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None or raw.strip() == "":
        return default
    lowered = raw.strip().lower()
    if lowered in ("1", "true", "yes", "on"):
        return True
    if lowered in ("0", "false", "no", "off"):
        return False
    return default


@dataclass
class AppConfig:
    """Runtime configuration for BLACK DRANZER.

    API keys are stored with `repr=False` so they are never printed when
    inspecting or logging the config object.
    """

    gemini_api_key: str = field(default="", repr=False)
    nvidia_api_key: str = field(default="", repr=False)
    ai_provider: str = "auto"
    nvidia_base_url: str = DEFAULT_NVIDIA_BASE_URL
    nvidia_model: str = DEFAULT_NVIDIA_MODEL
    nvidia_enable_thinking: bool = True
    model: str = DEFAULT_MODEL
    temperature: float = 0.7
    max_history: int = 20
    user_name: str = "Sir"
    db_path: Path = field(default_factory=lambda: PROJECT_ROOT / "database" / "black_dranzer.db")
    timeout_seconds: int = 45
    assistant_name: str = "BLACK DRANZER"
    start_mode: str = "dashboard"
    enable_voice: bool = True
    tts_engine: str = "edge"
    tts_voice: str = DEFAULT_TTS_VOICE
    tts_rate: int = 185
    tts_volume: float = 0.9
    log_level: str = "INFO"

    @property
    def has_valid_gemini_key(self) -> bool:
        return self.gemini_api_key.strip().lower() not in _PLACEHOLDER_KEYS

    @property
    def has_valid_nvidia_key(self) -> bool:
        return self.nvidia_api_key.strip().lower() not in _PLACEHOLDER_KEYS

    @property
    def active_provider(self) -> str:
        """Resolve which provider should handle AI requests."""
        pref = (self.ai_provider or "auto").strip().lower()
        if pref == "nvidia":
            return "nvidia"
        if pref == "gemini":
            return "gemini"
        # auto: prefer NVIDIA NIM when configured, otherwise Gemini
        if self.has_valid_nvidia_key:
            return "nvidia"
        if self.has_valid_gemini_key:
            return "gemini"
        return "nvidia"

    @property
    def active_model(self) -> str:
        return self.nvidia_model if self.active_provider == "nvidia" else self.model

    @property
    def has_valid_api_key(self) -> bool:
        """Return True if the active provider (or either provider in auto) has a key."""
        if self.ai_provider == "nvidia":
            return self.has_valid_nvidia_key
        if self.ai_provider == "gemini":
            return self.has_valid_gemini_key
        return self.has_valid_nvidia_key or self.has_valid_gemini_key

    @property
    def masked_api_key(self) -> str:
        """Return a masked version of the active provider's API key."""
        if self.active_provider == "nvidia":
            return mask_secret(self.nvidia_api_key)
        return mask_secret(self.gemini_api_key)

    def sanitize_error(self, message: str) -> str:
        """Strip raw API keys from any error string before showing or logging it."""
        return sanitize_text(message, self.gemini_api_key, self.nvidia_api_key)

    def safe_summary(self) -> dict[str, str | int | float | bool]:
        """Return a non-sensitive dictionary describing the active configuration."""
        return {
            "assistant_name": self.assistant_name,
            "active_provider": self.active_provider,
            "model": self.active_model,
            "gemini_model": self.model,
            "nvidia_model": self.nvidia_model,
            "nvidia_base_url": self.nvidia_base_url,
            "temperature": self.temperature,
            "max_history": self.max_history,
            "user_name": self.user_name,
            "start_mode": self.start_mode,
            "db_path": str(self.db_path),
            "timeout_seconds": self.timeout_seconds,
            "api_key_configured": self.has_valid_api_key,
            "api_key": self.masked_api_key,
            "nvidia_configured": self.has_valid_nvidia_key,
            "gemini_configured": self.has_valid_gemini_key,
            "tts_engine": self.tts_engine,
            "tts_voice": self.tts_voice,
        }


def load_config(env_path: Path | str | None = None, *, use_env_file: bool = True) -> AppConfig:
    """Load BLACK DRANZER configuration from `.env` and process environment variables."""
    if use_env_file:
        target_env = Path(env_path) if env_path is not None else DEFAULT_ENV_PATH
        if target_env.is_file():
            load_dotenv(dotenv_path=target_env, override=False)

    raw_gemini_key = (
        os.getenv("GEMINI_API_KEY")
        or os.getenv("GOOGLE_API_KEY")
        or ""
    ).strip()
    raw_nvidia_key = (os.getenv("NVIDIA_API_KEY") or "").strip()

    raw_provider = (os.getenv("DRANZER_AI_PROVIDER") or "auto").strip().lower()
    if raw_provider not in _VALID_PROVIDERS:
        raw_provider = "auto"

    nvidia_base_url = (os.getenv("NVIDIA_BASE_URL") or DEFAULT_NVIDIA_BASE_URL).strip() or DEFAULT_NVIDIA_BASE_URL
    nvidia_model = (os.getenv("NVIDIA_MODEL") or DEFAULT_NVIDIA_MODEL).strip() or DEFAULT_NVIDIA_MODEL
    nvidia_enable_thinking = _parse_bool(os.getenv("NVIDIA_ENABLE_THINKING"), True)

    raw_model = (
        os.getenv("GEMINI_MODEL")
        or os.getenv("DRANZER_MODEL")
        or DEFAULT_MODEL
    ).strip() or DEFAULT_MODEL

    temperature = _parse_float(os.getenv("DRANZER_TEMPERATURE"), 0.7, 0.0, 2.0)
    max_history = _parse_int(os.getenv("DRANZER_MAX_HISTORY"), 20, 2, 100)
    timeout_seconds = _parse_int(os.getenv("DRANZER_TIMEOUT_SECONDS"), 45, 5, 180)
    user_name = os.getenv("DRANZER_USER_NAME", "Sir").strip() or "Sir"
    assistant_name = os.getenv("DRANZER_ASSISTANT_NAME", "BLACK DRANZER").strip() or "BLACK DRANZER"
    start_mode = (os.getenv("DRANZER_START_MODE") or "dashboard").strip().lower()
    if start_mode not in ("dashboard", "floating"):
        start_mode = "dashboard"

    enable_voice = _parse_bool(os.getenv("DRANZER_ENABLE_VOICE"), True)
    tts_engine = (os.getenv("DRANZER_TTS_ENGINE") or "edge").strip().lower()
    if tts_engine not in ("edge", "sapi5"):
        tts_engine = "edge"
    tts_voice = (os.getenv("DRANZER_TTS_VOICE") or DEFAULT_TTS_VOICE).strip() or DEFAULT_TTS_VOICE
    tts_rate = _parse_int(os.getenv("DRANZER_TTS_RATE"), 185, 100, 300)
    tts_volume = _parse_float(os.getenv("DRANZER_TTS_VOLUME"), 0.9, 0.0, 1.0)
    log_level = (os.getenv("DRANZER_LOG_LEVEL") or "INFO").strip().upper()

    raw_db_path = os.getenv("DRANZER_DB_PATH", "database/black_dranzer.db").strip() or "database/black_dranzer.db"
    db_path = Path(raw_db_path)
    if not db_path.is_absolute():
        db_path = PROJECT_ROOT / db_path

    return AppConfig(
        gemini_api_key=raw_gemini_key,
        nvidia_api_key=raw_nvidia_key,
        ai_provider=raw_provider,
        nvidia_base_url=nvidia_base_url,
        nvidia_model=nvidia_model,
        nvidia_enable_thinking=nvidia_enable_thinking,
        model=raw_model,
        temperature=temperature,
        max_history=max_history,
        user_name=user_name,
        db_path=db_path,
        timeout_seconds=timeout_seconds,
        assistant_name=assistant_name,
        start_mode=start_mode,
        enable_voice=enable_voice,
        tts_engine=tts_engine,
        tts_voice=tts_voice,
        tts_rate=tts_rate,
        tts_volume=tts_volume,
        log_level=log_level,
    )
