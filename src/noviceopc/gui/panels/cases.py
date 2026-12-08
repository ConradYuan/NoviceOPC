"""The Cases tab: the teaching layouts, one description, one load button."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QLabel, QListWidget, QListWidgetItem, QPushButton, QTextBrowser, QVBoxLayout, QWidget

from ...process import CASES
from ..i18n import language, tr


class CasesPanel(QWidget):
    """Lists the cases and asks the window to load one. Loading is slow, so this panel never starts it itself."""

    loadRequested = Signal(str)        # case key

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        self.lbl_list = QLabel(self)
        self.lst_cases = QListWidget(self)
        for case in CASES:
            self.lst_cases.addItem(QListWidgetItem(case.key))
        self.lst_cases.setCurrentRow(0)
        self.txt_case = QTextBrowser(self)
        self.btn_load = QPushButton(self)
        self.lst_cases.currentRowChanged.connect(self._show_row)
        self.lst_cases.itemDoubleClicked.connect(lambda _item: self.btn_load.click())
        self.btn_load.clicked.connect(lambda: self.loadRequested.emit(CASES[self.lst_cases.currentRow()].key))
        lay.addWidget(self.lbl_list)
        lay.addWidget(self.lst_cases)
        lay.addWidget(self.txt_case, 1)
        lay.addWidget(self.btn_load)

    @property
    def current_key(self) -> str:
        return CASES[self.lst_cases.currentRow()].key

    def set_interactive(self, on: bool) -> None:
        self.lst_cases.setEnabled(on)
        self.btn_load.setEnabled(on)

    def retranslate(self) -> None:
        lang = language()
        self.lbl_list.setText(tr("case.list"))
        self.btn_load.setText(tr("case.load"))
        for row, case in enumerate(CASES):
            self.lst_cases.item(row).setText(case.title[lang])
        self._show_row(self.lst_cases.currentRow())

    def _show_row(self, row: int) -> None:
        if 0 <= row < len(CASES):
            case = CASES[row]
            self.txt_case.setHtml(f"<b>{case.title[language()]}</b><br>{case.summary[language()]}")
