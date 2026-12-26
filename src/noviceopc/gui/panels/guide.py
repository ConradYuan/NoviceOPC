"""The Guide tab: six steps through the physics, each with a button that performs it."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import theme
from ..content import STEPS
from ..i18n import language, tr


class GuidePanel(QWidget):
    """Shows one step at a time. It decides nothing: `actionRequested` carries the step's `kind` to the window."""

    actionRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.index = 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)
        self.lbl_step = QLabel(self)
        theme.set_role(self.lbl_step, "title")
        # A wrapped label rather than a text view: a step is three sentences, and a view that fills the tab showed
        # them in a box four times their height. Plain text on purpose -- the bodies are sentences, not markup.
        self.txt_body = QLabel(self)
        self.txt_body.setWordWrap(True)
        self.txt_body.setTextFormat(Qt.TextFormat.PlainText)
        theme.set_role(self.txt_body, "secondary")
        self.btn_do = QPushButton(self)
        theme.set_role(self.btn_do, "primary")
        self.btn_prev = QPushButton(self)
        self.btn_next = QPushButton(self)
        self.btn_do.clicked.connect(lambda: self.actionRequested.emit(STEPS[self.index].kind))
        self.btn_prev.clicked.connect(lambda: self.goto(self.index - 1))
        self.btn_next.clicked.connect(lambda: self.goto(self.index + 1))
        do_row = QHBoxLayout()
        do_row.setSpacing(8)
        do_row.addWidget(self.btn_do)
        do_row.addStretch(1)       # the button hugs its text instead of spanning the whole tab
        lay.addWidget(self.lbl_step)
        lay.addWidget(self.txt_body)
        lay.addLayout(do_row)
        nav = QHBoxLayout()
        nav.setSpacing(8)
        nav.addWidget(self.btn_prev)
        nav.addWidget(self.btn_next)
        nav.addStretch(1)

        lay.addLayout(nav)
        lay.addStretch(1)          # the buttons sit under the text; the rest of the tab is simply empty

    def goto(self, index: int) -> None:
        self.index = min(max(index, 0), len(STEPS) - 1)
        self.retranslate()

    def set_interactive(self, on: bool) -> None:
        self.btn_do.setEnabled(on)

    def retranslate(self) -> None:
        lang = language()
        step = STEPS[self.index]
        counter = tr("guide.step").format(n=self.index + 1, total=len(STEPS))
        self.lbl_step.setText(f"{step.title[lang]}    ({counter})")
        self.txt_body.setText(step.body[lang])
        self.btn_do.setText(step.action[lang])
        self.btn_prev.setText(tr("guide.prev"))
        self.btn_next.setText(tr("guide.next"))
        self.btn_prev.setEnabled(self.index > 0)
        self.btn_next.setEnabled(self.index < len(STEPS) - 1)
