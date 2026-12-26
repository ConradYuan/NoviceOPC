"""The learning library on screen: a card wall of lessons, and the views a card or the free-lab button opens.

The wall is the first thing a learner meets. Each card is one lesson, grouped under its shelf, and a finished lesson
keeps its tick across runs (:mod:`noviceopc.lessons.progress`). Opening a card builds a :class:`LessonPage`, which loads
only the panels that lesson asks for; opening 自由实验 builds the full editor, so nothing the old window could do is
lost -- it simply is not the first thing on screen any more.

The shell owns the progress file and the stack, and nothing else: the wall draws, the page drives, and a page tells the
shell when to write."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..lessons import LESSONS, LIBRARY, Lesson, Progress, lesson_by_key
from ..lessons.progress import load, save
from . import theme
from .i18n import LANGUAGE_LABELS, LANGUAGES, language, set_language, tr
from .lessonview import LessonPage
from .mainwindow import MainWindow

CARD_MIN_WIDTH = 300        # narrower than this and a card's summary wraps into a column of single words
CARD_GAP = 14               # the shelf grid's spacing, in both directions
WALL_MARGIN = 56            # the wall's own left + right margin (28 + 28)
BODY_MARGIN = 14            # the scrolling body's left + right margin (2 + 12)
MAX_COLUMNS = 3             # a fourth card would only make each one narrower


class LessonCard(QFrame):
    """One lesson as a card. A click is the whole API: the wall decides what opening it means."""

    clicked = Signal(str)

    def __init__(self, lesson: Lesson, done: bool, parent: QWidget | None = None):
        super().__init__(parent)
        self.lesson = lesson
        self.setObjectName("lessonCard")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(132)          # the height the content alone asks for: no empty band under the summary
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(8)
        self.lbl_title = QLabel(lesson.title[language()], self)
        theme.set_role(self.lbl_title, "title")
        self.lbl_title.setWordWrap(True)
        self.lbl_summary = QLabel(lesson.summary[language()], self)
        theme.set_role(self.lbl_summary, "secondary")
        self.lbl_summary.setWordWrap(True)
        self.lbl_meta = QLabel(self)
        theme.set_role(self.lbl_meta, "muted")
        self.state = QLabel(self)
        lay.addWidget(self.lbl_title)
        lay.addWidget(self.lbl_summary, 1)
        footer = QHBoxLayout()
        footer.addWidget(self.lbl_meta)
        footer.addStretch(1)
        footer.addWidget(self.state)
        lay.addLayout(footer)
        self.done = done
        self.retranslate()

    def retranslate(self) -> None:
        lang = language()
        self.lbl_title.setText(self.lesson.title[lang])
        self.lbl_summary.setText(self.lesson.summary[lang])
        self.lbl_meta.setText(tr("lib.meta").format(level=tr(f"lib.level.{self.lesson.level}"),
                                                   minutes=self.lesson.minutes, steps=len(self.lesson.steps)))
        self.state.setText(tr("lib.done") if self.done else tr("lib.not_started"))
        theme.set_role(self.state, "done" if self.done else "todo")

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.lesson.key)
            return
        super().mousePressEvent(event)


class _Shelf:
    """One grid of cards, and the column count it is drawn in -- so a resize knows whether there is anything to redo."""

    def __init__(self, grid: QGridLayout, cards: list[LessonCard]) -> None:
        self.grid = grid
        self.cards = cards
        self.cols = 0


class CardWall(QWidget):
    """The home screen: every shelf, every lesson, and the two ways out of it."""

    lessonChosen = Signal(str)
    freeRequested = Signal()
    languageChosen = Signal(str)

    def __init__(self, progress: Progress, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("cardWall")
        self.progress = progress
        self.cards: dict[str, LessonCard] = {}
        self._shelves: list[_Shelf] = []

        self.lbl_title = QLabel(self)
        theme.set_role(self.lbl_title, "wallTitle")
        self.lbl_sub = QLabel(self)
        theme.set_role(self.lbl_sub, "subtitle")
        self.lbl_sub.setWordWrap(True)
        self.cmb_language = QComboBox(self)
        for name in LANGUAGES:
            self.cmb_language.addItem(LANGUAGE_LABELS[name], name)
        self.cmb_language.setCurrentIndex(LANGUAGES.index(language()))
        self.cmb_language.currentIndexChanged.connect(
            lambda i: self.languageChosen.emit(str(self.cmb_language.itemData(i))))
        self.btn_free = QPushButton(self)
        theme.set_role(self.btn_free, "primary")
        self.btn_free.clicked.connect(self.freeRequested.emit)

        header = QHBoxLayout()
        head_col = QVBoxLayout()
        head_col.setSpacing(4)
        head_col.addWidget(self.lbl_title)
        head_col.addWidget(self.lbl_sub)
        header.addLayout(head_col, 1)
        header.addWidget(self.cmb_language, 0, Qt.AlignmentFlag.AlignTop)
        header.addWidget(self.btn_free, 0, Qt.AlignmentFlag.AlignTop)

        body = QWidget(self)
        body.setObjectName("cardWallBody")
        self.body_lay = QVBoxLayout(body)
        self.body_lay.setContentsMargins(2, 6, 12, 2)
        self.body_lay.setSpacing(6)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(body)
        self.scroll_area = scroll

        self.lbl_progress = QLabel(self)
        theme.set_role(self.lbl_progress, "muted")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 18)
        lay.setSpacing(10)
        lay.addLayout(header)
        lay.addWidget(scroll, 1)
        lay.addWidget(self.lbl_progress)
        self.refresh()

    def refresh(self) -> None:
        """Rebuild the shelves: a finished lesson changes one label, and rebuilding is cheap at four cards."""
        while self.body_lay.count():
            item = self.body_lay.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()
        self.cards.clear()
        self._shelves.clear()
        for shelf in LIBRARY:
            lbl = QLabel(shelf.title[language()], self)
            theme.set_role(lbl, "shelfTitle")
            sub = QLabel(shelf.summary[language()], self)
            theme.set_role(sub, "subtitle")
            sub.setWordWrap(True)
            self.body_lay.addSpacing(10)
            self.body_lay.addWidget(lbl)
            self.body_lay.addWidget(sub)
            grid_host = QWidget(self)
            grid = QGridLayout(grid_host)
            grid.setContentsMargins(0, 10, 0, 8)
            grid.setSpacing(CARD_GAP)
            cards = []
            for lesson in shelf.lessons:
                card = LessonCard(lesson, self.progress.is_complete(lesson.key), grid_host)
                card.clicked.connect(self.lessonChosen.emit)
                self.cards[lesson.key] = card
                cards.append(card)
            self._shelves.append(_Shelf(grid, cards))
            self.body_lay.addWidget(grid_host)
        self.body_lay.addStretch(1)
        self._place()                              # 0 columns above, so the first pass always draws them
        done = sum(1 for lesson in LESSONS if self.progress.is_complete(lesson.key))
        self.lbl_progress.setText(tr("lib.progress").format(done=done, total=len(LESSONS)))
        self.retranslate_labels()

    # ------------------------------------------------------------------ columns follow the window
    def _room_width(self) -> int:
        """How much width a shelf grid can use, before its own gaps."""
        view = self.scroll_area.viewport()
        if self.isVisible() and view.width() > 40:      # a scroll area that was never shown reports a token width
            return view.width() - BODY_MARGIN
        return self.width() - WALL_MARGIN - BODY_MARGIN

    def columns(self, n_cards: int) -> int:
        """As many columns as fit at CARD_MIN_WIDTH, never more cards than there are, never more than three."""
        room = self._room_width()
        fit = (room + CARD_GAP) // (CARD_MIN_WIDTH + CARD_GAP)
        return max(1, min(MAX_COLUMNS, n_cards, fit))

    def _place(self) -> None:
        """Lay each shelf out again when the width it has now asks for a different number of columns."""
        for shelf in self._shelves:
            cols = self.columns(len(shelf.cards))
            if cols == shelf.cols:
                continue
            shelf.cols = cols
            for card in shelf.cards:
                shelf.grid.removeWidget(card)
            for i, card in enumerate(shelf.cards):
                shelf.grid.addWidget(card, i // cols, i % cols)
            for col in range(MAX_COLUMNS):          # a column that is no longer used must not keep its share
                shelf.grid.setColumnStretch(col, 1 if col < cols else 0)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place()

    def retranslate_labels(self) -> None:
        self.lbl_title.setText(tr("lib.title"))
        self.lbl_sub.setText(tr("lib.sub"))
        self.btn_free.setText(tr("lib.free"))
        for card in self.cards.values():
            card.retranslate()

    def retranslate(self) -> None:
        self.refresh()


class FreePage(QWidget):
    """The full editor, unchanged, behind a way back to the wall."""

    closed = Signal()
    languageChanged = Signal(str)       # the shell owns the switch: this page only says which one was picked

    def __init__(self, case_key: str, lang: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.editor = MainWindow(case_key, lang)
        self.btn_back = QPushButton(self)
        theme.set_role(self.btn_back, "ghost")
        self.btn_back.clicked.connect(self.closed.emit)
        self.lbl_title = QLabel(self)
        theme.set_role(self.lbl_title, "title")
        header_host = QWidget(self)
        header_host.setObjectName("pageHeader")
        header = QHBoxLayout(header_host)
        header.setContentsMargins(10, 6, 10, 6)
        header.setSpacing(8)
        header.addWidget(self.btn_back)
        header.addWidget(self.lbl_title)
        header.addStretch(1)
        self.editor.move_settings_to(header)        # the free lab carries the same pair in the same place
        self.editor.cmb_language.currentIndexChanged.connect(
            lambda i: self.languageChanged.emit(str(self.editor.cmb_language.itemData(i))))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(header_host)
        lay.addWidget(self.editor, 1)
        self.retranslate()

    def retranslate(self) -> None:
        self.btn_back.setText(tr("rail.back"))
        self.lbl_title.setText(tr("lib.free_title"))
        self.editor.retranslate()

    def closeEvent(self, event) -> None:
        self.editor.close()
        super().closeEvent(event)


class LibraryWindow(QMainWindow):
    """The shell: the wall, whichever view is open, and the progress file that outlives both."""

    def __init__(self, lang: str = "zh", progress: Progress | None = None, progress_path: Path | None = None,
                 lesson: str | None = None, free: bool = False, case_key: str = "isolated_line"):
        super().__init__()
        set_language(lang)
        self.progress = progress if progress is not None else load(progress_path)
        self.progress_path = progress_path
        self.stack = QStackedWidget(self)
        self.setCentralWidget(self.stack)
        self.wall = CardWall(self.progress, self)
        self.wall.lessonChosen.connect(self.open_lesson)
        self.wall.freeRequested.connect(lambda: self.open_free(case_key))
        self.wall.languageChosen.connect(self.set_language_now)
        self.stack.addWidget(self.wall)
        self.page: LessonPage | FreePage | None = None
        self.resize(1280, 820)
        self.retranslate()
        if lesson is not None:
            self.open_lesson(lesson)
        elif free:
            self.open_free(case_key)

    # ------------------------------------------------------------------ pages
    def open_lesson(self, key: str) -> LessonPage:
        """Open one lesson: a fresh window that builds only the panels this lesson lists."""
        lesson = lesson_by_key(key)                       # KeyError for a typo, before anything is built
        self._close_page()
        page = LessonPage(lesson, language(), self.progress, self.progress.resume(key), self)
        page.closed.connect(self.show_wall)
        page.progressChanged.connect(self.save_progress)
        page.languageChanged.connect(self.set_language_now)
        self.page = page
        self.stack.addWidget(page)
        self.stack.setCurrentWidget(page)
        self.retranslate()
        return page

    def open_free(self, case_key: str = "isolated_line") -> FreePage:
        self._close_page()
        page = FreePage(case_key, language(), self)
        page.closed.connect(self.show_wall)
        page.languageChanged.connect(self.set_language_now)
        self.page = page
        self.stack.addWidget(page)
        self.stack.setCurrentWidget(page)
        return page

    def show_wall(self) -> None:
        self._close_page()
        self.wall.retranslate()                            # language and ticks may have changed while a page was open
        self._sync_pickers(language())
        self.stack.setCurrentWidget(self.wall)
        self.retranslate()

    def _close_page(self) -> None:
        if self.page is None:
            return
        page, self.page = self.page, None
        page.editor.close()                                # stop the worker thread before the page goes away
        self.stack.removeWidget(page)
        page.deleteLater()

    # ------------------------------------------------------------------ state
    def save_progress(self) -> None:
        """Write the file; the wall is redrawn when it is shown again, not on every step behind a page."""
        save(self.progress, self.progress_path)

    def set_language_now(self, lang: str) -> None:
        """The one place the UI language changes: every picker, the wall and whatever page is open.

        Two controls that can disagree are worse than one: the wall has a picker and a lesson page has the editor's, so
        a switch from either has to reach both -- and the editor, whose toolbar and panels are Chinese or English on
        their own account."""
        set_language(lang)
        self._sync_pickers(lang)
        self.wall.retranslate()
        if self.page is not None:
            self.page.retranslate()
        self.retranslate()

    def _sync_pickers(self, lang: str) -> None:
        """Put every language picker on `lang` without firing its handler (that would loop back into the switch)."""
        pickers = [self.wall.cmb_language]
        if self.page is not None:
            pickers.append(self.page.editor.cmb_language)
        for combo in pickers:
            index = combo.findData(lang)
            if index >= 0 and combo.currentIndex() != index:
                combo.blockSignals(True)
                combo.setCurrentIndex(index)
                combo.blockSignals(False)

    def retranslate(self) -> None:
        if self.page is None:
            self.setWindowTitle(tr("lib.title"))
        else:
            self.setWindowTitle(tr("app.title"))
