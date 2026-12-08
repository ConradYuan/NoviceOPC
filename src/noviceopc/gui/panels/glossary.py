"""The Glossary tab."""
from __future__ import annotations

from PySide6.QtWidgets import QAbstractItemView, QTableWidget, QTableWidgetItem

from ..content import GLOSSARY
from ..i18n import language, tr


class GlossaryPanel(QTableWidget):
    def __init__(self, parent=None):
        super().__init__(len(GLOSSARY), 2, parent)
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setWordWrap(True)

    def retranslate(self) -> None:
        lang = language()
        self.setHorizontalHeaderLabels([tr("glossary.term"), tr("glossary.meaning")])
        for row, (term, meaning) in enumerate(GLOSSARY):
            self.setItem(row, 0, QTableWidgetItem(term[lang]))
            self.setItem(row, 1, QTableWidgetItem(meaning[lang]))
        self.resizeColumnToContents(0)
