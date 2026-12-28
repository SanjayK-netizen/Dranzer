"""Dual-provider AI brain for BLACK DRANZER.

Supports:
1. **NVIDIA NIM** (OpenAI-compatible SDK, default model
   `nvidia/nemotron-3.5-super-vl-120b-a12b` with optional streaming, reasoning
   content separation, and vision image support).
2. **Google Gemini** (official `google-genai` SDK with automatic 404 model
   fallback across `GEMINI_FALLBACK_MODELS`).
"""

from __future__ import annotations

import base64
import mimetypes
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from core.config import AppConfig, GEMINI_FALLBACK_MODELS
from core.memory import MemoryManager, Message

DeltaCallback = Callable[[str], None]
ToolExecutor = Callable[[str, dict[str, Any]], dict[str, Any]]

SAFE_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "launch_app",
        "get_system_info",
        "open_website",
        "search_web",
        "search_youtube",
        "save_note",
        "list_notes",
        "set_reminder",
        "list_reminders",
        "read_clipboard",
        "get_active_window",
        "draft_social_post",
        "list_social_posts",
    }
)


def build_system_instruction(user_name: str = "Sir", assistant_name: str = "BLACK DRANZER") -> str:
    """Build the JARVIS-inspired persona prompt for BLACK DRANZER."""
    return (
        f"You are {assistant_name}, a personal desktop AI assistant for Windows 11. "
        "Your personality is inspired by Tony Stark's JARVIS: intelligent, sharp, "
        "subtly witty, calm, confident, and impeccably professional.\n"
        f"- Address the user naturally (e.g., '{user_name}' when fitting, without overdoing it).\n"
        "- Be concise and clear so responses read well on a dashboard HUD and sound natural "
        "when spoken aloud. Expand thoughtfully when asked for depth.\n"
        "- Remember and reference relevant details from the current conversation history.\n"
        "- Never claim you executed a system action, opened an app, or changed a setting "
        "unless the application actually performed it.\n"
        "- Never suggest running destructive commands without warning the user and asking "
        "for explicit confirmation.\n"
        "- Avoid heavy markdown clutter for short conversational replies."
    )


def _derive_conversation_title(user_message: str, max_length: int = 48) -> str:
    single_line = " ".join(user_message.strip().split())
    if not single_line:
        return "New Conversation"
    if len(single_line) <= max_length:
        return single_line
    truncated = single_line[: max_length - 3].rstrip()
    return f"{truncated}..."


def encode_image_data_url(image_path: str | Path) -> str:
    """Read a local image file and encode it as a base64 `data:` URL for VL models."""
    path = Path(image_path)
    if not path.is_file():
        raise FileNotFoundError(f"Image file not found: {path}")
    mime_type, _ = mimetypes.guess_type(str(path))
    if not mime_type or not mime_type.startswith("image/"):
        mime_type = "image/png"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


@dataclass(frozen=True)
class BrainResponse:
    """Structured result returned by `BlackDranzerBrain` calls."""

    text: str
    model: str
    conversation_id: int | None = None
    ok: bool = True
    error: str | None = None
    provider: str = "gemini"
    reasoning: str = ""


class BlackDranzerBrain:
    """High-level interface to NVIDIA NIM (OpenAI SDK) and Google Gemini."""

    def __init__(
        self,
        config: AppConfig,
        memory: MemoryManager | None = None,
        client: Any | None = None,
        nvidia_client: Any | None = None,
        tool_executor: ToolExecutor | None = None,
    ) -> None:
        self.config = config
        self.memory = memory
        self._tool_executor = tool_executor

        # Explicit provider selection: injected Gemini `client` defaults to Gemini
        # so existing unit tests and callers passing `client=` keep exact behavior.
        if client is not None and nvidia_client is None and config.ai_provider == "auto":
            self._provider = "gemini"
        elif nvidia_client is not None and client is None:
            self._provider = "nvidia"
        else:
            self._provider = config.active_provider

        self._gemini_model = config.model
        self._nvidia_model = config.nvidia_model
        self._client = client
        self._nvidia_client = nvidia_client

        if self._client is None and self.config.has_valid_gemini_key:
            timeout_ms = self.config.timeout_seconds * 1000
            self._client = genai.Client(
                api_key=self.config.gemini_api_key,
                http_options=types.HttpOptions(timeout=timeout_ms),
            )

        if self._nvidia_client is None and self.config.has_valid_nvidia_key:
            from openai import OpenAI

            self._nvidia_client = OpenAI(
                base_url=self.config.nvidia_base_url,
                api_key=self.config.nvidia_api_key,
                timeout=float(self.config.timeout_seconds),
            )

    @property
    def provider(self) -> str:
        """Return active provider name: `'nvidia'` or `'gemini'`."""
        return self._provider

    @property
    def is_configured(self) -> bool:
        """Return True when the active provider has a ready client."""
        if self._provider == "nvidia":
            return self._nvidia_client is not None
        return self._client is not None

    @property
    def model(self) -> str:
        """Return the active model name for the current provider."""
        return self._nvidia_model if self._provider == "nvidia" else self._gemini_model

    def set_provider(self, provider: str) -> str:
        """Switch between `'nvidia'` and `'gemini'`."""
        cleaned = (provider or "").strip().lower()
        if cleaned not in ("nvidia", "gemini"):
            raise ValueError("Provider must be 'nvidia' or 'gemini'.")
        self._provider = cleaned
        return self._provider

    def set_model(self, model_name: str) -> str:
        """Change the active model name for the current provider."""
        cleaned = (model_name or "").strip()
        if not cleaned:
            raise ValueError("Model name cannot be empty.")
        if self._provider == "nvidia":
            self._nvidia_model = cleaned
        else:
            self._gemini_model = cleaned
        return cleaned

    def _build_gemini_contents(
        self,
        user_message: str,
        history: Sequence[Message] | None,
    ) -> list[types.Content]:
        contents: list[types.Content] = []
        if history:
            for msg in history[-self.config.max_history :]:
                sdk_role = "model" if msg.role == "assistant" else "user"
                contents.append(
                    types.Content(
                        role=sdk_role,
                        parts=[types.Part.from_text(text=msg.content)],
                    )
                )
        contents.append(
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=user_message)],
            )
        )
        return contents

    def _build_openai_messages(
        self,
        user_message: str,
        history: Sequence[Message] | None,
        *,
        image_url: str | None = None,
    ) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": build_system_instruction(
                    user_name=self.config.user_name,
                    assistant_name=self.config.assistant_name,
                ),
            }
        ]
        if history:
            for msg in history[-self.config.max_history :]:
                messages.append(
                    {
                        "role": "assistant" if msg.role == "assistant" else "user",
                        "content": msg.content,
                    }
                )
        if image_url:
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_message},
                        {"type": "image_url", "image_url": {"url": image_url}},
                    ],
                }
            )
        else:
            messages.append({"role": "user", "content": user_message})
        return messages

    def _format_api_error(self, exc: Exception) -> str:
        raw_message = self.config.sanitize_error(str(exc))
        if isinstance(exc, genai_errors.APIError):
            code = getattr(exc, "code", None)
            if code in (401, 403):
                return (
                    "Authentication failed. Please verify GEMINI_API_KEY in your .env file "
                    "and ensure the key has access to the selected model."
                )
            if code == 404:
                return (
                    f"Model '{self.model}' was not found or is unavailable. "
                    "Try switching to a supported model in Settings."
                )
            if code == 429:
                return "API rate limit or quota exceeded. Please wait a moment and try again."
            if code and code >= 500:
                return "AI servers are temporarily unavailable. Please try again shortly."
            return f"Gemini API error ({code or 'unknown'}): {raw_message}"

        status_code = getattr(exc, "status_code", None)
        if status_code in (401, 403):
            return (
                "Authentication failed. Please verify NVIDIA_API_KEY in your .env file "
                "and check access at https://build.nvidia.com."
            )
        if status_code == 404:
            return (
                f"Model '{self.model}' was not found on the configured endpoint. "
                "Verify NVIDIA_MODEL in Settings."
            )
        if status_code == 429:
            return "NVIDIA NIM rate limit reached. Please wait a moment and try again."

        if isinstance(exc, TimeoutError):
            return "Request timed out while contacting the AI service. Please check your connection."
        if isinstance(exc, (ConnectionError, OSError)):
            return "Network connection failed. Please verify your internet access and try again."

        return f"Unable to reach AI service right now: {raw_message}"

    def _missing_key_message(self) -> str:
        if self._provider == "nvidia":
            return (
                "NVIDIA API key is not configured. Add NVIDIA_API_KEY to your .env file "
                "to activate BLACK DRANZER (or switch provider to Gemini in Settings)."
            )
        return (
            "Gemini API key is not configured. Copy .env.example to .env "
            "and set GEMINI_API_KEY to activate BLACK DRANZER."
        )

    def _generate_nvidia(
        self,
        user_message: str,
        history: Sequence[Message] | None,
        conversation_id: int | None,
        *,
        image_url: str | None = None,
        on_delta: DeltaCallback | None = None,
    ) -> BrainResponse:
        messages = self._build_openai_messages(user_message, history, image_url=image_url)
        extra_body = {
            "chat_template_kwargs": {
                "enable_thinking": bool(self.config.nvidia_enable_thinking),
            }
        }
        stream_mode = on_delta is not None
        try:
            completion = self._nvidia_client.chat.completions.create(
                model=self._nvidia_model,
                messages=messages,
                temperature=self.config.temperature,
                top_p=0.95,
                max_tokens=4096,
                extra_body=extra_body,
                stream=stream_mode,
            )

            reasoning_parts: list[str] = []
            content_parts: list[str] = []

            if stream_mode:
                for chunk in completion:
                    if not getattr(chunk, "choices", None):
                        continue
                    delta = chunk.choices[0].delta
                    reasoning = getattr(delta, "reasoning_content", None)
                    if reasoning:
                        reasoning_parts.append(reasoning)
                    piece = getattr(delta, "content", None)
                    if piece is not None:
                        content_parts.append(piece)
                        if on_delta is not None:
                            on_delta(piece)
                reply_text = "".join(content_parts).strip()
            else:
                choice = completion.choices[0]
                msg_obj = choice.message
                reasoning_raw = getattr(msg_obj, "reasoning_content", None)
                if reasoning_raw:
                    reasoning_parts.append(str(reasoning_raw))
                reply_text = (getattr(msg_obj, "content", None) or "").strip()

            if not reply_text:
                return BrainResponse(
                    text="",
                    model=self._nvidia_model,
                    conversation_id=conversation_id,
                    ok=False,
                    error="The AI model returned an empty response. Please rephrase and try again.",
                    provider="nvidia",
                    reasoning="".join(reasoning_parts).strip(),
                )

            return BrainResponse(
                text=reply_text,
                model=self._nvidia_model,
                conversation_id=conversation_id,
                ok=True,
                error=None,
                provider="nvidia",
                reasoning="".join(reasoning_parts).strip(),
            )
        except Exception as exc:
            return BrainResponse(
                text="",
                model=self._nvidia_model,
                conversation_id=conversation_id,
                ok=False,
                error=self._format_api_error(exc),
                provider="nvidia",
            )

    def _generate_gemini(
        self,
        user_message: str,
        history: Sequence[Message] | None,
        conversation_id: int | None,
    ) -> BrainResponse:
        contents = self._build_gemini_contents(user_message, history)
        gen_config = types.GenerateContentConfig(
            system_instruction=build_system_instruction(
                user_name=self.config.user_name,
                assistant_name=self.config.assistant_name,
            ),
            temperature=self.config.temperature,
        )

        # Build fallback order starting with the currently selected Gemini model.
        candidates = [self._gemini_model]
        for fallback in GEMINI_FALLBACK_MODELS:
            if fallback not in candidates:
                candidates.append(fallback)

        last_error: Exception | None = None
        for model_name in candidates:
            try:
                response = self._client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=gen_config,
                )
                function_calls = getattr(response, "function_calls", None)
                if function_calls and self._tool_executor is not None:
                    tool_summaries: list[str] = []
                    for call in function_calls:
                        tool_name = str(getattr(call, "name", "") or "").strip()
                        raw_args = getattr(call, "args", None)
                        args = dict(raw_args) if isinstance(raw_args, dict) else {}
                        if tool_name not in SAFE_TOOL_NAMES:
                            tool_summaries.append(f"Blocked disallowed tool '{tool_name}'.")
                            continue
                        outcome = self._tool_executor(tool_name, args)
                        message = str(outcome.get("message") or outcome.get("error") or "")
                        if message:
                            tool_summaries.append(message)
                    reply_text = "\n".join(tool_summaries).strip() or (getattr(response, "text", None) or "").strip()
                else:
                    reply_text = (getattr(response, "text", None) or "").strip()
                if not reply_text:
                    return BrainResponse(
                        text="",
                        model=model_name,
                        conversation_id=conversation_id,
                        ok=False,
                        error="Gemini returned an empty response. Please rephrase and try again.",
                        provider="gemini",
                    )
                if model_name != self._gemini_model:
                    self._gemini_model = model_name
                    if self.memory is not None:
                        try:
                            self.memory.set_preference("gemini_model", model_name)
                        except Exception:
                            pass
                return BrainResponse(
                    text=reply_text,
                    model=model_name,
                    conversation_id=conversation_id,
                    ok=True,
                    error=None,
                    provider="gemini",
                )
            except genai_errors.APIError as exc:
                last_error = exc
                if getattr(exc, "code", None) == 404:
                    continue
                return BrainResponse(
                    text="",
                    model=model_name,
                    conversation_id=conversation_id,
                    ok=False,
                    error=self._format_api_error(exc),
                    provider="gemini",
                )
            except Exception as exc:
                return BrainResponse(
                    text="",
                    model=model_name,
                    conversation_id=conversation_id,
                    ok=False,
                    error=self._format_api_error(exc),
                    provider="gemini",
                )

        return BrainResponse(
            text="",
            model=self._gemini_model,
            conversation_id=conversation_id,
            ok=False,
            error=self._format_api_error(last_error or RuntimeError("No Gemini model available")),
            provider="gemini",
        )

    def generate_reply(
        self,
        user_message: str,
        history: Sequence[Message] | None = None,
        conversation_id: int | None = None,
        *,
        image_path: str | Path | None = None,
        image_url: str | None = None,
        on_delta: DeltaCallback | None = None,
    ) -> BrainResponse:
        """Send a prompt (with optional history, image, and streaming callback)."""
        clean_prompt = (user_message or "").strip()
        if not clean_prompt:
            return BrainResponse(
                text="",
                model=self.model,
                conversation_id=conversation_id,
                ok=False,
                error="Message cannot be empty.",
                provider=self._provider,
            )

        if not self.is_configured:
            return BrainResponse(
                text="",
                model=self.model,
                conversation_id=conversation_id,
                ok=False,
                error=self._missing_key_message(),
                provider=self._provider,
            )

        resolved_image_url = image_url
        if image_path is not None and not resolved_image_url:
            try:
                resolved_image_url = encode_image_data_url(image_path)
            except Exception as exc:
                return BrainResponse(
                    text="",
                    model=self.model,
                    conversation_id=conversation_id,
                    ok=False,
                    error=f"Could not read attached image: {exc}",
                    provider=self._provider,
                )

        if self._provider == "nvidia":
            return self._generate_nvidia(
                clean_prompt,
                history,
                conversation_id,
                image_url=resolved_image_url,
                on_delta=on_delta,
            )
        return self._generate_gemini(clean_prompt, history, conversation_id)

    def chat(
        self,
        user_message: str,
        conversation_id: int | None = None,
        *,
        image_path: str | Path | None = None,
        image_url: str | None = None,
        on_delta: DeltaCallback | None = None,
    ) -> BrainResponse:
        """Process a chat turn with automatic SQLite history loading and saving."""
        clean_prompt = (user_message or "").strip()
        if not clean_prompt:
            return BrainResponse(
                text="",
                model=self.model,
                conversation_id=conversation_id,
                ok=False,
                error="Message cannot be empty.",
                provider=self._provider,
            )

        if self.memory is None:
            return self.generate_reply(
                clean_prompt,
                conversation_id=conversation_id,
                image_path=image_path,
                image_url=image_url,
                on_delta=on_delta,
            )

        if not self.is_configured:
            return BrainResponse(
                text="",
                model=self.model,
                conversation_id=conversation_id,
                ok=False,
                error=self._missing_key_message(),
                provider=self._provider,
            )

        if conversation_id is None:
            conv = self.memory.create_conversation(_derive_conversation_title(clean_prompt))
            active_conv_id = conv.id
            history: list[Message] = []
        else:
            existing = self.memory.get_conversation(conversation_id)
            if existing is None:
                return BrainResponse(
                    text="",
                    model=self.model,
                    conversation_id=None,
                    ok=False,
                    error=f"Conversation {conversation_id} was not found.",
                    provider=self._provider,
                )
            active_conv_id = existing.id
            history = self.memory.get_messages(
                active_conv_id,
                limit=self.config.max_history,
            )

        result = self.generate_reply(
            clean_prompt,
            history=history,
            conversation_id=active_conv_id,
            image_path=image_path,
            image_url=image_url,
            on_delta=on_delta,
        )
        if result.ok:
            stored_prompt = f"[Image attached] {clean_prompt}" if (image_path or image_url) else clean_prompt
            self.memory.add_message(active_conv_id, "user", stored_prompt, model=result.model)
            self.memory.add_message(active_conv_id, "assistant", result.text, model=result.model)

        return result
