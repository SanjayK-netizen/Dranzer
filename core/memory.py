"""SQLite persistence layer for BLACK DRANZER conversations, preferences, notes, and reminders.

API credentials are strictly forbidden from being stored in this database;
they must live only in `.env` or environment variables.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

_FORBIDDEN_KEY_SUBSTRINGS = (
    "api_key",
    "apikey",
    "secret",
    "password",
    "access_token",
    "auth_token",
)

_VALID_ROLES = ("user", "assistant")


def _utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class Conversation:
    """Metadata for a saved conversation thread."""

    id: int
    title: str
    created_at: str
    updated_at: str
    message_count: int = 0


@dataclass(frozen=True)
class Message:
    """A single chat message belonging to a conversation."""

    id: int
    conversation_id: int
    role: str
    content: str
    model: str | None
    created_at: str


@dataclass(frozen=True)
class Note:
    """A personal note saved by the user."""

    id: int
    title: str
    content: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class Reminder:
    """A countdown reminder scheduled by the user."""

    id: int
    message: str
    due_at: str
    fired: bool
    created_at: str


@dataclass(frozen=True)
class SocialPost:
    """A saved, scheduled, or published social media post."""

    id: int
    platform: str
    content: str
    status: str
    scheduled_at: str | None
    image_url: str
    published_url: str
    due_notified: bool
    created_at: str
    updated_at: str


class MemoryManager:
    """Thread-safe SQLite manager for BLACK DRANZER memory, notes, and reminders."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._initialize_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Yield a configured SQLite connection and commit/rollback cleanly."""
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), timeout=10.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _initialize_schema(self) -> None:
        """Create required database tables if they do not already exist."""
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id INTEGER NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    model TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (conversation_id)
                        REFERENCES conversations(id)
                        ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_messages_conversation_id
                    ON messages(conversation_id, id);

                CREATE TABLE IF NOT EXISTS preferences (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    message TEXT NOT NULL,
                    due_at TEXT NOT NULL,
                    fired INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS social_posts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    platform TEXT NOT NULL CHECK(platform IN ('linkedin', 'x', 'instagram', 'youtube')),
                    content TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('draft', 'scheduled', 'posted')),
                    scheduled_at TEXT,
                    image_url TEXT NOT NULL DEFAULT '',
                    published_url TEXT NOT NULL DEFAULT '',
                    due_notified INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_social_posts_status_schedule
                    ON social_posts(status, scheduled_at);
                """
            )

    # ------------------------------------------------------------------
    # Conversations
    # ------------------------------------------------------------------

    def create_conversation(self, title: str = "New Conversation") -> Conversation:
        clean_title = (title or "New Conversation").strip()[:120]
        now = _utc_now_iso()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO conversations (title, created_at, updated_at)
                VALUES (?, ?, ?)
                """,
                (clean_title, now, now),
            )
            conv_id = int(cursor.lastrowid)
        return Conversation(
            id=conv_id,
            title=clean_title,
            created_at=now,
            updated_at=now,
            message_count=0,
        )

    def list_conversations(self, limit: int = 50) -> list[Conversation]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    c.id,
                    c.title,
                    c.created_at,
                    c.updated_at,
                    COUNT(m.id) AS message_count
                FROM conversations c
                LEFT JOIN messages m ON m.conversation_id = c.id
                GROUP BY c.id
                ORDER BY c.updated_at DESC, c.id DESC
                LIMIT ?
                """,
                (max(1, limit),),
            ).fetchall()
        return [
            Conversation(
                id=row["id"],
                title=row["title"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                message_count=row["message_count"],
            )
            for row in rows
        ]

    def get_conversation(self, conversation_id: int) -> Conversation | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    c.id,
                    c.title,
                    c.created_at,
                    c.updated_at,
                    COUNT(m.id) AS message_count
                FROM conversations c
                LEFT JOIN messages m ON m.conversation_id = c.id
                WHERE c.id = ?
                GROUP BY c.id
                """,
                (conversation_id,),
            ).fetchone()
        if row is None:
            return None
        return Conversation(
            id=row["id"],
            title=row["title"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            message_count=row["message_count"],
        )

    def rename_conversation(self, conversation_id: int, new_title: str) -> bool:
        clean_title = (new_title or "").strip()[:120]
        if not clean_title:
            raise ValueError("Conversation title cannot be empty.")
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE conversations
                SET title = ?, updated_at = ?
                WHERE id = ?
                """,
                (clean_title, _utc_now_iso(), conversation_id),
            )
            return cursor.rowcount > 0

    def delete_conversation(self, conversation_id: int) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM conversations WHERE id = ?",
                (conversation_id,),
            )
            return cursor.rowcount > 0

    def clear_all_conversations(self) -> int:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM conversations")
            return cursor.rowcount

    # ------------------------------------------------------------------
    # Messages
    # ------------------------------------------------------------------

    def add_message(
        self,
        conversation_id: int,
        role: str,
        content: str,
        model: str | None = None,
    ) -> Message:
        if role not in _VALID_ROLES:
            raise ValueError(f"Invalid role '{role}'. Expected one of {_VALID_ROLES}.")
        clean_content = content.strip()
        if not clean_content:
            raise ValueError("Message content cannot be empty.")

        now = _utc_now_iso()
        with self._connect() as conn:
            exists = conn.execute(
                "SELECT 1 FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if exists is None:
                raise ValueError(f"Conversation {conversation_id} does not exist.")

            cursor = conn.execute(
                """
                INSERT INTO messages (conversation_id, role, content, model, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (conversation_id, role, clean_content, model, now),
            )
            msg_id = int(cursor.lastrowid)
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (now, conversation_id),
            )

        return Message(
            id=msg_id,
            conversation_id=conversation_id,
            role=role,
            content=clean_content,
            model=model,
            created_at=now,
        )

    def get_messages(
        self,
        conversation_id: int,
        limit: int | None = None,
    ) -> list[Message]:
        with self._connect() as conn:
            if limit is not None and limit > 0:
                rows = conn.execute(
                    """
                    SELECT * FROM (
                        SELECT id, conversation_id, role, content, model, created_at
                        FROM messages
                        WHERE conversation_id = ?
                        ORDER BY id DESC
                        LIMIT ?
                    )
                    ORDER BY id ASC
                    """,
                    (conversation_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, conversation_id, role, content, model, created_at
                    FROM messages
                    WHERE conversation_id = ?
                    ORDER BY id ASC
                    """,
                    (conversation_id,),
                ).fetchall()

        return [
            Message(
                id=row["id"],
                conversation_id=row["conversation_id"],
                role=row["role"],
                content=row["content"],
                model=row["model"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    # ------------------------------------------------------------------
    # Preferences (strictly non-secret settings)
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_preference_key(key: str) -> str:
        clean_key = (key or "").strip()
        if not clean_key:
            raise ValueError("Preference key cannot be empty.")
        lowered = clean_key.lower()
        for forbidden in _FORBIDDEN_KEY_SUBSTRINGS:
            if forbidden in lowered:
                raise ValueError(
                    f"Refusing to store sensitive key '{clean_key}' in SQLite. "
                    "Keep credentials in .env only."
                )
        return clean_key

    def set_preference(self, key: str, value: str) -> None:
        clean_key = self._validate_preference_key(key)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO preferences (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (clean_key, str(value), _utc_now_iso()),
            )

    def get_preference(self, key: str, default: str | None = None) -> str | None:
        clean_key = (key or "").strip()
        if not clean_key:
            return default
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM preferences WHERE key = ?",
                (clean_key,),
            ).fetchone()
        return row["value"] if row is not None else default

    def delete_preference(self, key: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM preferences WHERE key = ?",
                ((key or "").strip(),),
            )
            return cursor.rowcount > 0

    def list_preferences(self) -> dict[str, str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT key, value FROM preferences ORDER BY key ASC"
            ).fetchall()
        return {row["key"]: row["value"] for row in rows}

    # ------------------------------------------------------------------
    # Notes
    # ------------------------------------------------------------------

    def add_note(self, title: str, content: str) -> Note:
        clean_title = (title or "Untitled Note").strip()[:120]
        clean_content = (content or "").strip()
        if not clean_content:
            raise ValueError("Note content cannot be empty.")
        now = _utc_now_iso()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO notes (title, content, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (clean_title, clean_content, now, now),
            )
            note_id = int(cursor.lastrowid)
        return Note(
            id=note_id,
            title=clean_title,
            content=clean_content,
            created_at=now,
            updated_at=now,
        )

    def list_notes(self, limit: int = 100) -> list[Note]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, title, content, created_at, updated_at
                FROM notes
                ORDER BY updated_at DESC, id DESC
                LIMIT ?
                """,
                (max(1, limit),),
            ).fetchall()
        return [
            Note(
                id=row["id"],
                title=row["title"],
                content=row["content"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    def delete_note(self, note_id: int) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            return cursor.rowcount > 0

    # ------------------------------------------------------------------
    # Reminders / Timers
    # ------------------------------------------------------------------

    def add_reminder(self, message: str, delay_seconds: float) -> Reminder:
        clean_message = (message or "").strip()[:300]
        if not clean_message:
            raise ValueError("Reminder message cannot be empty.")
        seconds = max(1.0, float(delay_seconds))
        now_dt = datetime.now(timezone.utc)
        due_dt = now_dt + timedelta(seconds=seconds)
        now_iso = now_dt.isoformat(timespec="seconds")
        due_iso = due_dt.isoformat(timespec="seconds")
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO reminders (message, due_at, fired, created_at)
                VALUES (?, ?, 0, ?)
                """,
                (clean_message, due_iso, now_iso),
            )
            reminder_id = int(cursor.lastrowid)
        return Reminder(
            id=reminder_id,
            message=clean_message,
            due_at=due_iso,
            fired=False,
            created_at=now_iso,
        )

    def list_reminders(self, *, include_fired: bool = False) -> list[Reminder]:
        with self._connect() as conn:
            if include_fired:
                rows = conn.execute(
                    """
                    SELECT id, message, due_at, fired, created_at
                    FROM reminders
                    ORDER BY fired ASC, due_at ASC
                    """
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, message, due_at, fired, created_at
                    FROM reminders
                    WHERE fired = 0
                    ORDER BY due_at ASC
                    """
                ).fetchall()
        return [
            Reminder(
                id=row["id"],
                message=row["message"],
                due_at=row["due_at"],
                fired=bool(row["fired"]),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def get_due_reminders(self) -> list[Reminder]:
        """Return unfired reminders whose `due_at` has passed."""
        now_iso = _utc_now_iso()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, message, due_at, fired, created_at
                FROM reminders
                WHERE fired = 0 AND due_at <= ?
                ORDER BY due_at ASC
                """,
                (now_iso,),
            ).fetchall()
        return [
            Reminder(
                id=row["id"],
                message=row["message"],
                due_at=row["due_at"],
                fired=bool(row["fired"]),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def mark_reminder_fired(self, reminder_id: int) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE reminders SET fired = 1 WHERE id = ?",
                (reminder_id,),
            )
            return cursor.rowcount > 0

    def delete_reminder(self, reminder_id: int) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
            return cursor.rowcount > 0

    # ------------------------------------------------------------------
    # Social media content calendar
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_social_schedule(scheduled_at: str | None, status: str) -> str | None:
        if status not in ("draft", "scheduled"):
            raise ValueError("Social posts can only be saved as drafts or scheduled.")
        if status != "scheduled":
            return None
        if not scheduled_at:
            raise ValueError("Choose a date and time for the scheduled post.")
        try:
            scheduled = datetime.fromisoformat(scheduled_at)
        except ValueError as exc:
            raise ValueError("Scheduled time must be a valid ISO date and time.") from exc
        if scheduled.tzinfo is None:
            scheduled = scheduled.astimezone()
        scheduled = scheduled.astimezone(timezone.utc)
        if scheduled <= datetime.now(timezone.utc):
            raise ValueError("Scheduled time must be in the future.")
        return scheduled.isoformat(timespec="seconds")

    @staticmethod
    def _social_post_from_row(row: sqlite3.Row) -> SocialPost:
        return SocialPost(
            id=row["id"],
            platform=row["platform"],
            content=row["content"],
            status=row["status"],
            scheduled_at=row["scheduled_at"],
            image_url=row["image_url"],
            published_url=row["published_url"],
            due_notified=bool(row["due_notified"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_social_post(
        self,
        platform: str,
        content: str,
        *,
        status: str = "draft",
        scheduled_at: str | None = None,
        image_url: str = "",
    ) -> SocialPost:
        if platform not in ("linkedin", "x", "instagram", "youtube"):
            raise ValueError("Unsupported social platform.")
        clean_content = (content or "").strip()
        if not clean_content:
            raise ValueError("Post content cannot be empty.")
        if len(clean_content) > 5000:
            raise ValueError("Post content cannot exceed 5000 characters.")
        normalized_schedule = self._normalize_social_schedule(scheduled_at, status)
        now = _utc_now_iso()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO social_posts (
                    platform, content, status, scheduled_at, image_url, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    platform,
                    clean_content,
                    status,
                    normalized_schedule,
                    (image_url or "").strip()[:2000],
                    now,
                    now,
                ),
            )
            post_id = cursor.lastrowid
            if post_id is None:
                raise sqlite3.DatabaseError("SQLite did not return the new social post ID.")
            row = conn.execute(
                "SELECT * FROM social_posts WHERE id = ?",
                (post_id,),
            ).fetchone()
            if row is None:
                raise sqlite3.DatabaseError("The newly saved social post could not be reloaded.")
        return self._social_post_from_row(row)

    def update_social_post(
        self,
        post_id: int,
        platform: str,
        content: str,
        *,
        status: str = "draft",
        scheduled_at: str | None = None,
        image_url: str = "",
    ) -> bool:
        if platform not in ("linkedin", "x", "instagram", "youtube"):
            raise ValueError("Unsupported social platform.")
        clean_content = (content or "").strip()
        if not clean_content:
            raise ValueError("Post content cannot be empty.")
        if len(clean_content) > 5000:
            raise ValueError("Post content cannot exceed 5000 characters.")
        normalized_schedule = self._normalize_social_schedule(scheduled_at, status)
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT status FROM social_posts WHERE id = ?",
                (post_id,),
            ).fetchone()
            if existing is None:
                return False
            if existing["status"] == "posted":
                raise ValueError("Published posts cannot be edited.")
            cursor = conn.execute(
                """
                UPDATE social_posts
                SET platform = ?, content = ?, status = ?, scheduled_at = ?,
                    image_url = ?, due_notified = 0, updated_at = ?
                WHERE id = ?
                """,
                (
                    platform,
                    clean_content,
                    status,
                    normalized_schedule,
                    (image_url or "").strip()[:2000],
                    _utc_now_iso(),
                    post_id,
                ),
            )
            return cursor.rowcount > 0

    def get_social_post(self, post_id: int) -> SocialPost | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM social_posts WHERE id = ?",
                (post_id,),
            ).fetchone()
        return self._social_post_from_row(row) if row is not None else None

    def list_social_posts(self, *, status: str | None = None) -> list[SocialPost]:
        if status is not None and status not in ("draft", "scheduled", "posted"):
            raise ValueError("Social post status must be draft, scheduled, or posted.")
        with self._connect() as conn:
            if status is None:
                rows = conn.execute(
                    "SELECT * FROM social_posts ORDER BY updated_at DESC, id DESC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM social_posts WHERE status = ? ORDER BY scheduled_at, updated_at DESC, id DESC",
                    (status,),
                ).fetchall()
        return [self._social_post_from_row(row) for row in rows]

    def get_due_social_posts(self) -> list[SocialPost]:
        now = _utc_now_iso()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM social_posts
                WHERE status = 'scheduled' AND due_notified = 0 AND scheduled_at <= ?
                ORDER BY scheduled_at ASC, id ASC
                """,
                (now,),
            ).fetchall()
        return [self._social_post_from_row(row) for row in rows]

    def mark_social_post_due_notified(self, post_id: int) -> bool:
        now = _utc_now_iso()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE social_posts
                SET due_notified = 1, updated_at = ?
                WHERE id = ? AND status = 'scheduled' AND due_notified = 0
                    AND scheduled_at <= ?
                """,
                (now, post_id, now),
            )
            return cursor.rowcount > 0

    def mark_social_post_published(self, post_id: int, published_url: str = "") -> bool:
        now = _utc_now_iso()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE social_posts
                SET status = 'posted', scheduled_at = NULL, published_url = ?,
                    due_notified = 1, updated_at = ?
                WHERE id = ? AND status IN ('draft', 'scheduled')
                """,
                ((published_url or "").strip()[:2000], now, post_id),
            )
            return cursor.rowcount > 0

    def delete_social_post(self, post_id: int) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM social_posts WHERE id = ?", (post_id,))
            return cursor.rowcount > 0
