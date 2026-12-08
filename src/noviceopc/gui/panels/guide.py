"""The Guide tab: six steps through the physics, each with a button that performs it."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QLabel, QPushButton, QTextBrowser, QVBoxLayout, QWidget

from ..content import STEPS
from ..i18n import language, tr


class GuidePanel(QWidget):
    """Shows one step at a time. It decides nothing: `actionRequested` carries the step's `kind` to the window."""

    actionRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.index = 0
        lay = QVBoxLayout(self)
        self.lbl_step = QLabel(self)
        self.lbl_step.setStyleSheet("font-weight: 600;")
        self.txt_body = QTextBrowser(self)
        self.txt_body.setOpenExternalLinks(False)
        self.btn_do = QPushButton(self)
        self.btn_prev = QPushButton(self)
        self.btn_next = QPushButton(self)
        self.btn_do.clicked.connect(lambda: self.actionRequested.emit(STEPS[self.index].kind))
        self.btn_prev.clicked.connect(lambda: self.goto(self.index - 1))
        self.btn_next.clicked.connect(lambda: self.goto(self.index + 1))
        lay.addWidget(self.lbl_step)
        lay.addWidget(self.txt_body, 1)
        lay.addWidget(self.btn_do)
        lay.addWidget(self.btn_prev)
        lay.addWidget(self.btn_next)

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
        self.txt_body.setHtml(step.body[lang])
        self.btn_do.setText(step.action[lang])
        self.btn_prev.setText(tr("guide.prev"))
        self.btn_next.setText(tr("guide.next"))
        self.btn_prev.setEnabled(self.index > 0)
        self.btn_next.setEnabled(self.index < len(STEPS) - 1)
