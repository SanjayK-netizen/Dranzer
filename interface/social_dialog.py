"""Social post composer and SQLite-backed content calendar."""

from __future__ import annotations

from datetime import datetime
from sqlite3 import Error as SQLiteError

from PySide6.QtCore import QDateTime, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.memory import MemoryManager, SocialPost
from core.social import (
    COMPOSER_URLS,
    PLATFORM_LABELS,
    PLATFORM_LIMITS,
    SocialPlatform,
    SocialPublisher,
    is_social_platform,
    social_platform_label,
)
from interface import theme
from interface.widgets import ConfirmActionDialog


class SocialStudioDialog(QDialog):
    """Create, schedule, and optionally publish social media posts."""

    generate_requested = Signal(str, str, str)  # platform, topic, tone
    publish_requested = Signal(int, str, str, str)  # post id, platform, text, image URL

    def __init__(
        self,
        memory: MemoryManager,
        publisher: SocialPublisher,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._memory = memory
        self._publisher = publisher
        self._post_id: int | None = None
        self._post_status = "draft"
        self.setWindowTitle("BLACK DRANZER — Social Media Studio")
        self.resize(820, 620)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        tabs = QTabWidget()
        tabs.addTab(self._build_composer_tab(), "Composer")
        tabs.addTab(self._build_calendar_tab(), "Content Calendar")
        root.addWidget(tabs, 1)

        footer = QHBoxLayout()
        self._status_label = QLabel("Posts are saved locally in your SQLite content calendar.")
        self._status_label.setWordWrap(True)
        self._status_label.setObjectName("mutedText")
        footer.addWidget(self._status_label, 1)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        root.addLayout(footer)

        self._refresh_calendar()
        self._update_character_count()

    def _build_composer_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        form = QFormLayout()
        self._platform_combo = QComboBox()
        for platform, label in PLATFORM_LABELS.items():
            self._platform_combo.addItem(label, platform)
        self._platform_combo.currentIndexChanged.connect(lambda: self._on_platform_changed())
        form.addRow("Platform:", self._platform_combo)

        topic_row = QHBoxLayout()
        self._topic_edit = QLineEdit()
        self._topic_edit.setPlaceholderText("What should the post be about?")
        self._tone_combo = QComboBox()
        self._tone_combo.addItems(
            ["Professional", "Conversational", "Witty", "Educational", "Inspiring"]
        )
        topic_row.addWidget(self._topic_edit, 1)
        topic_row.addWidget(self._tone_combo)
        form.addRow("Topic and tone:", topic_row)

        self._image_url_edit = QLineEdit()
        self._image_url_edit.setPlaceholderText("Public image URL (required for Instagram API publishing)")
        self._image_url_label = QLabel("Instagram image:")
        form.addRow(self._image_url_label, self._image_url_edit)
        layout.addLayout(form)

        self._content_edit = QTextEdit()
        self._content_edit.setPlaceholderText("Write a post or generate a first draft...")
        self._content_edit.textChanged.connect(self._update_character_count)
        layout.addWidget(self._content_edit, 1)

        actions = QHBoxLayout()
        self._generate_btn = QPushButton("Generate with AI")
        self._generate_btn.setObjectName("primaryBtn")
        self._generate_btn.clicked.connect(self._request_generation)
        self._save_btn = QPushButton("Save Draft")
        self._save_btn.clicked.connect(lambda: self._save_post("draft"))
        self._schedule_btn = QPushButton("Schedule")
        self._schedule_btn.clicked.connect(lambda: self._save_post("scheduled"))
        self._copy_open_btn = QPushButton("Copy & Open Composer")
        self._copy_open_btn.clicked.connect(self._copy_and_open)
        self._publish_btn = QPushButton("Publish via API...")
        self._publish_btn.setObjectName("dangerBtn")
        self._publish_btn.clicked.connect(self._confirm_publish)
        for button in (
            self._generate_btn,
            self._save_btn,
            self._schedule_btn,
            self._copy_open_btn,
            self._publish_btn,
        ):
            actions.addWidget(button)
        layout.addLayout(actions)

        schedule_row = QHBoxLayout()
        schedule_row.addWidget(QLabel("Schedule for:"))
        self._schedule_edit = QDateTimeEdit(QDateTime.currentDateTime().addSecs(3600))
        self._schedule_edit.setCalendarPopup(True)
        self._schedule_edit.setDisplayFormat("yyyy-MM-dd  HH:mm")
        schedule_row.addWidget(self._schedule_edit)
        schedule_row.addStretch(1)
        self._character_label = QLabel()
        schedule_row.addWidget(self._character_label)
        layout.addLayout(schedule_row)
        self._on_platform_changed()
        return tab

    def _build_calendar_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.addWidget(QLabel("Draft, scheduled, and published posts are stored on this device."))
        self._calendar_list = QListWidget()
        self._calendar_list.itemDoubleClicked.connect(lambda: self._load_selected())
        layout.addWidget(self._calendar_list, 1)

        actions = QHBoxLayout()
        load_btn = QPushButton("Load Selected")
        load_btn.clicked.connect(self._load_selected)
        delete_btn = QPushButton("Delete Selected")
        delete_btn.clicked.connect(self._delete_selected)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self._refresh_calendar)
        actions.addWidget(load_btn)
        actions.addWidget(delete_btn)
        actions.addStretch(1)
        actions.addWidget(refresh_btn)
        layout.addLayout(actions)
        return tab

    def _selected_platform(self) -> SocialPlatform:
        platform = self._platform_combo.currentData()
        if not is_social_platform(platform):
            raise RuntimeError("The selected social platform is invalid.")
        return platform

    def _on_platform_changed(self) -> None:
        platform = self._selected_platform()
        self._content_edit.setPlaceholderText(
            f"Write a {PLATFORM_LABELS[platform]} post or generate a first draft..."
        )
        self._publish_btn.setEnabled(
            self._publisher.can_publish(platform) and self._post_status != "posted"
        )
        self._publish_btn.setToolTip(
            "Requires optional platform API credentials in .env and confirmation."
            if self._publisher.can_publish(platform)
            else "Optional official API credentials are not configured for this platform."
        )
        self._image_url_label.setVisible(platform == "instagram")
        self._image_url_edit.setVisible(platform == "instagram")
        self._update_character_count()

    def prefill(self, platform: str, topic: str, tone: str) -> None:
        platform_index = self._platform_combo.findData(platform)
        if platform_index >= 0:
            self._platform_combo.setCurrentIndex(platform_index)
        self._topic_edit.setText(topic)
        tone_index = self._tone_combo.findText(tone.capitalize())
        if tone_index >= 0:
            self._tone_combo.setCurrentIndex(tone_index)

    def _update_character_count(self) -> None:
        platform = self._selected_platform()
        count = len(self._content_edit.toPlainText())
        limit = PLATFORM_LIMITS[platform]
        remaining = limit - count
        self._character_label.setText(f"{count}/{limit} characters")
        over_limit = remaining < 0
        color = theme.ACCENT_ALERT if over_limit else theme.TEXT_MUTED
        self._character_label.setStyleSheet(f"color: {color};")
        can_edit = self._post_status != "posted"
        self._save_btn.setEnabled(can_edit and count > 0 and not over_limit)
        self._schedule_btn.setEnabled(can_edit and count > 0 and not over_limit)
        self._copy_open_btn.setEnabled(count > 0 and not over_limit)
        self._publish_btn.setEnabled(
            can_edit and count > 0 and not over_limit and self._publisher.can_publish(platform)
        )

    def _request_generation(self) -> None:
        topic = self._topic_edit.text().strip()
        if not topic:
            self._status_label.setText("Enter a topic before asking the AI to draft a post.")
            return
        self._generate_btn.setDisabled(True)
        self._status_label.setText("Generating a platform-specific draft...")
        self.generate_requested.emit(
            self._selected_platform(),
            topic,
            self._tone_combo.currentText(),
        )

    def set_generation_result(self, text: str, error: str = "") -> None:
        self._generate_btn.setEnabled(True)
        if error:
            self._status_label.setText(f"Could not generate post: {error}")
            return
        self._content_edit.setPlainText((text or "").strip())
        self._status_label.setText("Draft generated. Review it before saving or publishing.")

    def _save_post(self, status: str) -> SocialPost | None:
        content = self._content_edit.toPlainText().strip()
        if not content:
            self._status_label.setText("Enter or generate post text first.")
            return None
        schedule = (
            self._schedule_edit.dateTime().toString(Qt.DateFormat.ISODate)
            if status == "scheduled"
            else None
        )
        try:
            if self._post_id is None:
                post = self._memory.create_social_post(
                    self._selected_platform(),
                    content,
                    status=status,
                    scheduled_at=schedule,
                    image_url=self._image_url_edit.text(),
                )
            else:
                updated = self._memory.update_social_post(
                    self._post_id,
                    self._selected_platform(),
                    content,
                    status=status,
                    scheduled_at=schedule,
                    image_url=self._image_url_edit.text(),
                )
                if not updated:
                    self._status_label.setText("This post no longer exists. Save it again as a new draft.")
                    self._post_id = None
                    return None
                post = self._memory.get_social_post(self._post_id)
                if post is None:
                    self._status_label.setText("Saved post could not be reloaded.")
                    return None
        except (ValueError, SQLiteError) as exc:
            self._status_label.setText(f"Could not save post: {exc}")
            return None

        self._post_id = post.id
        self._post_status = post.status
        self._refresh_calendar()
        self._update_character_count()
        if post.status == "scheduled":
            self._status_label.setText(f"Post scheduled for {post.scheduled_at}.")
        else:
            self._status_label.setText("Draft saved locally.")
        return post

    def _copy_and_open(self) -> None:
        text = self._content_edit.toPlainText().strip()
        if not text or len(text) > PLATFORM_LIMITS[self._selected_platform()]:
            self._status_label.setText("Add a post within the selected platform's character limit first.")
            return
        QApplication.clipboard().setText(text)
        url = COMPOSER_URLS[self._selected_platform()]
        if QDesktopServices.openUrl(QUrl(url)):
            self._status_label.setText("Post copied. The platform composer is open; review and publish there.")
        else:
            self._status_label.setText("Post copied, but Windows could not open the platform composer.")

    def _confirm_publish(self) -> None:
        post = self._save_post("draft")
        if post is None:
            return
        if not self._publisher.can_publish(post.platform):
            self._status_label.setText("Publishing is not configured. Use Copy & Open Composer instead.")
            return
        preview = post.content if len(post.content) <= 240 else post.content[:237] + "..."
        dialog = ConfirmActionDialog(
            f"Publish to {social_platform_label(post.platform)}?",
            f"This will publish immediately from your connected account.\n\n{preview}\n\nProceed only if you have reviewed the final text.",
            self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self._publish_btn.setDisabled(True)
        self._status_label.setText("Publishing post...")
        self.setEnabled(False)
        self.publish_requested.emit(
            post.id,
            post.platform,
            post.content,
            post.image_url,
        )

    def set_publish_result(self, post_id: int, success: bool, message: str) -> None:
        if success:
            self._post_id = post_id
            self._post_status = "posted"
            self._refresh_calendar()
            self._update_character_count()
        else:
            self._publish_btn.setEnabled(
                self._publisher.can_publish(self._selected_platform())
                and self._post_status != "posted"
            )
        self._status_label.setText(message)
        self.setEnabled(True)

    def _refresh_calendar(self) -> None:
        self._calendar_list.clear()
        for post in self._memory.list_social_posts():
            when = post.scheduled_at or post.updated_at
            try:
                shown_time = datetime.fromisoformat(when).astimezone().strftime("%Y-%m-%d %H:%M")
            except ValueError:
                shown_time = when
            excerpt = " ".join(post.content.split())
            if len(excerpt) > 72:
                excerpt = excerpt[:69] + "..."
            item = QListWidgetItem(
                f"{post.status.upper()}  |  {social_platform_label(post.platform)}  |  {shown_time}\n{excerpt}"
            )
            item.setData(Qt.ItemDataRole.UserRole, post.id)
            self._calendar_list.addItem(item)

    def _load_selected(self) -> None:
        item = self._calendar_list.currentItem()
        if item is None:
            self._status_label.setText("Select a post in the content calendar first.")
            return
        post = self._memory.get_social_post(int(item.data(Qt.ItemDataRole.UserRole)))
        if post is None:
            self._status_label.setText("That post no longer exists.")
            self._refresh_calendar()
            return
        index = self._platform_combo.findData(post.platform)
        if index >= 0:
            self._platform_combo.setCurrentIndex(index)
        self._content_edit.setPlainText(post.content)
        self._image_url_edit.setText(post.image_url)
        self._post_id = post.id
        self._post_status = post.status
        if post.scheduled_at:
            self._schedule_edit.setDateTime(QDateTime.fromString(post.scheduled_at, Qt.DateFormat.ISODate))
        self._update_character_count()
        self._status_label.setText(f"Loaded {post.status} post #{post.id}.")

    def _delete_selected(self) -> None:
        item = self._calendar_list.currentItem()
        if item is None:
            self._status_label.setText("Select a post in the content calendar first.")
            return
        post_id = int(item.data(Qt.ItemDataRole.UserRole))
        if self._memory.delete_social_post(post_id):
            if self._post_id == post_id:
                self._post_id = None
                self._post_status = "draft"
                self._content_edit.clear()
            self._refresh_calendar()
            self._update_character_count()
            self._status_label.setText(f"Deleted post #{post_id}.")
        else:
            self._status_label.setText("That post no longer exists.")
