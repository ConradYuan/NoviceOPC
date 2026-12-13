"""The Glossary tab."""
from __future__ import annotations

from PySide6.QtWidgets import QAbstractItemView, QTableWidget, QTableWidgetItem

from ..content import GLOSSARY, term_index
from ..i18n import language, tr


class GlossaryPanel(QTableWidget):
    def __init__(self, parent=None):
        super().__init__(len(GLOSSARY), 2, parent)
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setWordWrap(True)

    def show_term(self, key: str) -> bool:
        """Select the row of one term, so a view that mentions it can send the reader here. False when unknown."""
        row = term_index(key)
        if row is None:
            return False
        self.selectRow(row)
        item = self.item(row, 0)
        if item is not None:
            self.scrollToItem(item)
        return True

    def retranslate(self) -> None:
        lang = language()
        self.setHorizontalHeaderLabels([tr("glossary.term"), tr("glossary.meaning")])
        for row, (term, meaning) in enumerate(GLOSSARY):
            self.setItem(row, 0, QTableWidgetItem(term[lang]))
            self.setItem(row, 1, QTableWidgetItem(meaning[lang]))
        self.resizeColumnToContents(0)
