"""Colours shared by the views, so one EPE number looks the same wherever it is drawn."""
from __future__ import annotations

from PySide6.QtGui import QColor

EPE_OK_NM = 1.0          # below this an edge counts as converged
EPE_BAD_NM = 20.0        # the colour ramp saturates here


def epe_color(epe: float) -> QColor:
    """Green at 0 nm, amber around 10 nm, red from 20 nm on."""
    t = float(min(abs(epe), EPE_BAD_NM) / EPE_BAD_NM)
    if t < 0.5:
        a, b = QColor(60, 200, 120), QColor(240, 190, 60)
    else:
        a, b = QColor(240, 190, 60), QColor(235, 70, 60)
    k = t * 2.0 if t < 0.5 else (t - 0.5) * 2.0
    return QColor(int(a.red() + (b.red() - a.red()) * k), int(a.green() + (b.green() - a.green()) * k),
                  int(a.blue() + (b.blue() - a.blue()) * k))
