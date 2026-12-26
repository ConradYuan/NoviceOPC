"""The lesson view: the editor trimmed to the panels one lesson needs, plus the rail that walks its steps.

The rail is the GUI end of the same strings the headless runner reads. It hands a step's `action` to
`MainWindow.do_step`, waits for the window to stop working, evaluates the step's `check` against what is on screen, and
only then offers the next step. A step that teaches by being watched (`case:`, `node:`, `show:`) runs when it opens; a
step that teaches by being done (`threshold:`, `drag:`, `auto:`) waits for the learner and offers a one-click
demonstration instead -- doing it for them would remove the thing the step is about.

Nothing here reimplements a check: :class:`WindowState` adapts the live window to the same ``State`` protocol the
runner satisfies, so a lesson cannot mean one thing headless and another on screen."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..lessons import Lesson, Progress, Verdict, evaluate, parse_action
from ..preview import PreviewEngine
from ..preview.engine import Frame
from ..process import node_matching
from . import theme
from .i18n import language, set_language, tr
from .mainwindow import MainWindow

SETUP_VERBS = ("observe", "case", "node", "show")   # run when the step opens; the rest wait for the learner
POLL_MS = 80                                # how often the rail asks the window whether it is done working
WAIT_S = 25.0                               # how long a self-running step gets before its verdict is just reported


class WindowState:
    """What :func:`noviceopc.lessons.evaluate` reads, taken from the window as it is now.

    The two numbers a check cannot read off the engine -- where "raised" and "better" are measured from -- are captured
    when the step opens, exactly as the runner captures them when it loads a case or a node."""

    def __init__(self, win: MainWindow, baseline_rms: float, base_threshold: float):
        self.win = win
        self.baseline_rms = baseline_rms
        self.base_threshold = base_threshold

    @property
    def case_key(self) -> str:
        return self.win.case.key if self.win.case is not None else ""

    @property
    def node_key(self) -> str | None:
        node = node_matching(self.engine.imager)
        return node.key if node is not None else None

    @property
    def engine(self) -> PreviewEngine:
        return self.win.canvas.require_engine()

    @property
    def frame(self) -> Frame:
        frame = self.win.canvas.frame
        if frame is None:                       # checked before evaluating; the type needs the guarantee
            raise RuntimeError("nothing has been rendered yet")
        return frame

    @property
    def threshold(self) -> float:
        return self.win.threshold()


class StepRail(QWidget):
    """One lesson's steps: what this step says, what it asks for, and whether it is done.

    `stepDone` reports a finished step (1-based) so the page can bookmark it; `finished` means the last one is done."""

    stepDone = Signal(int)
    finished = Signal()

    def __init__(self, lesson: Lesson, editor: MainWindow, start: int = 0, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("stepRail")
        self.lesson = lesson
        self.editor = editor
        self.index = min(max(start, 0), len(lesson.steps) - 1)
        self.results: list[Verdict | None] = [None] * len(lesson.steps)
        self.skipped: set[int] = set()
        self._baseline = 0.0
        self._base_threshold = 0.0
        self._need_base = True
        self._rebase = False
        self._queued: str | None = None
        self._watching = False
        self._deadline = 0.0
        self._updating = False
        self._done = False

        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._poll)
        self.editor.canvas.frameRendered.connect(self._on_frame)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(9)
        self.lbl_counter = QLabel(self)
        theme.set_role(self.lbl_counter, "muted")
        self.lbl_title = QLabel(self)
        self.lbl_title.setWordWrap(True)
        theme.set_role(self.lbl_title, "title")
        self.list_steps = QListWidget(self)
        self.list_steps.setMaximumHeight(158)
        self.list_steps.setAlternatingRowColors(True)
        self.list_steps.currentRowChanged.connect(self._on_row)
        self.progress = QProgressBar(self)
        self.progress.setTextVisible(False)
        self.progress.setMaximumHeight(8)
        self.txt_body = QLabel(self)
        self.txt_body.setWordWrap(True)
        self.txt_body.setTextFormat(Qt.TextFormat.PlainText)
        self.txt_body.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        theme.set_role(self.txt_body, "secondary")
        self.lbl_hint = QLabel(self)
        self.lbl_hint.setWordWrap(True)
        theme.set_role(self.lbl_hint, "hint")
        self.lbl_verdict = QLabel(self)
        self.lbl_verdict.setWordWrap(True)
        self.btn_run = QPushButton(self)
        self.btn_check = QPushButton(self)
        theme.set_role(self.btn_check, "primary")
        self.btn_skip = QPushButton(self)
        theme.set_role(self.btn_skip, "ghost")
        self.row_nav = QHBoxLayout()
        self.row_nav.setSpacing(8)
        self.btn_prev = QPushButton(self)
        self.btn_next = QPushButton(self)
        theme.set_role(self.btn_next, "primary")
        self.btn_run.clicked.connect(self.run_action)
        self.btn_check.clicked.connect(self.check)
        self.btn_skip.clicked.connect(self.skip)
        self.btn_prev.clicked.connect(lambda: self.enter(self.index - 1))
        self.btn_next.clicked.connect(lambda: self.enter(self.index + 1))
        self.actions_row = QHBoxLayout()
        self.actions_row.setSpacing(8)
        self.actions_row.addWidget(self.btn_run)
        self.actions_row.addWidget(self.btn_check)
        self.actions_row.addStretch(1)      # the pair hugs its text instead of spanning the rail as two full-width bars
        self.row_nav.addWidget(self.btn_prev)
        self.row_nav.addWidget(self.btn_next)

        lay.addWidget(self.lbl_counter)
        lay.addWidget(self.lbl_title)
        lay.addWidget(self.list_steps)
        lay.addWidget(self.progress)
        # The step's text, its verdict and the buttons that act on it stay one block; the slack of a tall window pools
        # above the navigation pair, which then sits at the bottom like a footer instead of floating mid-column.
        lay.addWidget(self.txt_body)
        lay.addWidget(self.lbl_hint)
        lay.addWidget(self.lbl_verdict)
        lay.addLayout(self.actions_row)
        lay.addStretch(1)
        lay.addLayout(self.row_nav)
        lay.addWidget(self.btn_skip)

    # ------------------------------------------------------------------ reading the window
    def _state(self) -> WindowState | None:
        if self.editor.canvas.engine is None or self.editor.canvas.frame is None:
            return None
        return WindowState(self.editor, self._baseline, self._base_threshold)

    def _rms(self) -> float:
        state = self._state()
        if state is None:
            return 0.0
        epe = state.frame.epe
        return float((epe ** 2).mean() ** 0.5) if len(epe) else 0.0

    def _capture_baseline(self) -> None:
        """What "better than when the step opened" means, and the anchor "raised" is measured against."""
        self._baseline = self._rms()
        try:
            self._base_threshold = self.editor.base_threshold()
        except (RuntimeError, ValueError):       # no engine yet: the next render captures it
            self._base_threshold = 0.0
        self._need_base = not (self.editor.canvas.engine is not None and self.editor.canvas.frame is not None)

    def _on_frame(self, _frame: Frame) -> None:
        """The first frame of a lesson arrives after the page is built: that is when the baseline becomes real."""
        if self._need_base:
            self._capture_baseline()

    # ------------------------------------------------------------------ walking
    def enter(self, index: int) -> None:
        """Open a step: show it, re-baseline, and run the part of it that is a demonstration."""
        self.index = min(max(index, 0), len(self.lesson.steps) - 1)
        step = self.lesson.steps[self.index]
        self._set_verdict(self.results[self.index])
        self._capture_baseline()
        verb, _ = parse_action(step.action)
        if verb in SETUP_VERBS:
            self._queue(step.action)
        self._refresh()

    def run_action(self) -> None:
        """Do this step's action for the learner, then watch the check until it passes (or the wait runs out)."""
        self._queue(self.lesson.steps[self.index].action)

    def check(self) -> Verdict | None:
        """Evaluate the step's check now, without doing anything first (the learner may have done it by hand)."""
        state = self._state()
        if state is None:
            return None
        verdict = evaluate(self.lesson.steps[self.index].check, state)
        self._set_verdict(verdict)
        if verdict.ok:
            self._pass(verdict)
        self._refresh()
        return verdict

    def skip(self) -> None:
        """Move on without meeting the check: a stuck learner is worse than an unfinished step.

        A skip never ticks the lesson -- the rail simply stops asking -- so the card stays unticked for a replay."""
        self.skipped.add(self.index)
        self._set_verdict(None)
        if self.index < len(self.lesson.steps) - 1:
            self.enter(self.index + 1)
            return
        self._refresh()

    def next_enabled(self) -> bool:
        """Whether the current step is done (or skipped), i.e. whether the rail can move on."""
        return self.btn_next.isEnabled()

    @property
    def working(self) -> bool:
        """True while a self-running step is still being watched, or the editor is busy."""
        return self._queued is not None or self._watching or self.editor.busy

    def _queue(self, action: str) -> None:
        if self.editor.busy:
            self._queued = action                # the case is still being anchored: run it when the window is free
        else:
            self._run(action)
        self._timer.start()

    def _run(self, action: str) -> None:
        verb, _ = parse_action(action)
        self._rebase = verb in ("case", "node")
        try:
            self.editor.do_step(action)
        except ValueError as exc:                # a broken action in a lesson is a catalogue bug, said out loud
            self.lbl_verdict.setText(str(exc))
            theme.set_role(self.lbl_verdict, "bad")
            return
        self._watching = True
        self._deadline = time.monotonic() + WAIT_S

    def _poll(self) -> None:
        if self.editor.busy:                     # a case or node is being anchored: nothing new is on screen yet
            return
        if self._queued is not None:
            action, self._queued = self._queued, None
            self._run(action)
            return
        if self.editor.canvas.rendering:
            return
        if self._rebase:
            self._rebase = False
            self._capture_baseline()
        if not self._watching:
            self._timer.stop()
            return
        verdict = self.check()
        if verdict is not None and verdict.ok:
            self._watching = False
            self._timer.stop()
        elif time.monotonic() >= self._deadline:
            self._watching = False
            self._timer.stop()
            self.lbl_hint.setText(tr("rail.hint").format(hint=self._hint()))
            self.lbl_hint.setVisible(True)

    @property
    def all_passed(self) -> bool:
        """True when every step ended with an ok verdict: exactly what a tick on the wall claims."""
        return all(verdict is not None and verdict.ok for verdict in self.results)

    def _pass(self, verdict: Verdict) -> None:
        self.results[self.index] = verdict
        self.stepDone.emit(self.index + 1)
        # The last step passing is not a finished lesson: the rail lets a learner open any step, so a tick has to mean
        # every step, the same reason `skip` refuses to tick.
        if self.index >= len(self.lesson.steps) - 1 and self.all_passed and not self._done:
            self._finish()

    def _finish(self) -> None:
        if self._done:
            return
        self._done = True
        self.finished.emit()

    # ------------------------------------------------------------------ painting
    def _set_verdict(self, verdict: Verdict | None) -> None:
        if verdict is None:
            self.lbl_verdict.setText("")
            theme.set_role(self.lbl_verdict, "")
            return
        detail = "" if self.lesson.steps[self.index].check == "always" else verdict.detail
        # `always` is a narrative step: the checker's detail reads "narrative step", which is English internal
        # shorthand and nothing a learner needs under a Chinese "完成：".
        if detail:
            self.lbl_verdict.setText(tr("rail.pass" if verdict.ok else "rail.fail").format(detail=detail))
        else:
            self.lbl_verdict.setText(tr("rail.pass_plain" if verdict.ok else "rail.fail"))
        theme.set_role(self.lbl_verdict, "ok" if verdict.ok else "bad")

    def _hint(self) -> str:
        step = self.lesson.steps[self.index]
        return step.hint[language()] if step.hint is not None else tr("rail.hint_generic")

    def _on_row(self, row: int) -> None:
        if self._updating or row < 0 or row == self.index:
            return
        self.enter(row)

    def _refresh_list(self) -> None:
        self._updating = True
        self.list_steps.clear()
        for i, step in enumerate(self.lesson.steps):
            verdict = self.results[i]
            # Filled dot for a passed step, hollow for a pending one, a dash for a skipped one. Only glyphs the UI font
            # actually carries: "✔"/"⤼" fall back to tofu boxes under Microsoft YaHei, so a tick is drawn as a dot.
            mark = "●" if verdict is not None and verdict.ok else "–" if i in self.skipped else "○"
            self.list_steps.addItem(QListWidgetItem(f"{mark}  {i + 1}. {step.title[language()]}"))
        rows = self.list_steps.count() or 1
        row_h = self.list_steps.sizeHintForRow(0) or 24
        height = min(rows, 6) * row_h + 2 * self.list_steps.frameWidth() + 12     # hug the steps, never cut one in half
        self.list_steps.setMinimumHeight(height)
        self.list_steps.setMaximumHeight(height)
        # A list sized to its content still grows a one-pixel scrollbar through rounding; only ask for one past six.
        self.list_steps.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded if rows > 6 else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_steps.setCurrentRow(self.index)
        self._updating = False

    def _refresh(self) -> None:
        step = self.lesson.steps[self.index]
        verdict = self.results[self.index]
        done = verdict is not None and verdict.ok
        self.lbl_counter.setText(tr("rail.counter").format(i=self.index + 1, n=len(self.lesson.steps))
                                 + f"    {self.lesson.title[language()]}")
        self.lbl_title.setText(step.title[language()])
        self.txt_body.setText(step.body[language()])
        self.progress.setRange(0, len(self.lesson.steps))
        self.progress.setValue(sum(1 for r in self.results if r is not None and r.ok) + len(self.skipped))
        self.lbl_hint.setText(tr("rail.hint").format(hint=self._hint()))
        self.lbl_hint.setVisible(not done and self.index not in self.skipped)
        self.btn_run.setText(tr("rail.run"))
        self.btn_run.setVisible(not done and self.index not in self.skipped)
        self.btn_check.setText(tr("rail.check"))
        self.btn_check.setVisible(not done and self.index not in self.skipped)
        self.btn_skip.setText(tr("rail.skip"))
        self.btn_prev.setText(tr("rail.prev"))
        self.btn_next.setText(tr("rail.next"))
        self.btn_prev.setEnabled(self.index > 0)
        self.btn_next.setEnabled(done or self.index in self.skipped)
        self._refresh_list()

    def retranslate(self) -> None:
        self._refresh()


class LessonPage(QWidget):
    """One lesson on screen: the window built for the panels it asks for, and the rail beside it."""

    closed = Signal()
    progressChanged = Signal()          # the shell writes the file, so a page never touches the filesystem
    languageChanged = Signal(str)       # the shell owns the switch: this page only says which one was picked

    def __init__(self, lesson: Lesson, lang: str, progress: Progress, start: int = 0,
                 parent: QWidget | None = None):
        super().__init__(parent)
        if language() != lang:
            set_language(lang)
        self.lesson = lesson
        self.progress = progress
        self.editor = MainWindow(lesson.case, lang, lesson.all_panels, node=lesson.node)
        # A lesson is a guided flow, not a workbench: the toolbar keeps every action the menus hold, and dropping the
        # menu row leaves one header instead of three stacked bars above the canvas.
        self.editor.menuBar().setVisible(False)
        self.rail = StepRail(lesson, self.editor, start, self)
        self.rail.stepDone.connect(self._on_step_done)
        self.rail.finished.connect(self._on_finished)

        header_host = QWidget(self)
        header_host.setObjectName("pageHeader")
        header = QHBoxLayout(header_host)
        header.setContentsMargins(10, 6, 12, 6)
        header.setSpacing(8)
        self.btn_back = QPushButton(self)
        theme.set_role(self.btn_back, "ghost")
        self.btn_back.clicked.connect(self.closed.emit)
        self.lbl_title = QLabel(self)
        theme.set_role(self.lbl_title, "title")
        # The language picker is the editor's, moved up here with 质量 by `move_settings_to`: one control, so a lesson
        # cannot show two different answers to "which language is this in".
        self.cmb_language = self.editor.cmb_language
        self.cmb_language.currentIndexChanged.connect(self._on_language)
        header.addWidget(self.btn_back)
        header.addWidget(self.lbl_title)
        header.addStretch(1)
        self.editor.move_settings_to(header)         # 质量/语言 belong beside the page title, not in a cramped toolbar

        split = QSplitter(Qt.Orientation.Horizontal, self)
        split.addWidget(self.editor)
        split.addWidget(self.rail)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        split.setSizes([1000, 380])
        split.setChildrenCollapsible(False)
        split.setHandleWidth(10)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(header_host)
        lay.addWidget(split, 1)
        self.retranslate()
        self.rail.enter(start)

    def _on_step_done(self, step: int) -> None:
        total = len(self.lesson.steps)
        # A bookmark, unless every step is done: passing the last step after jumping to it must not tick the lesson,
        # which is the same rule `StepRail.skip` follows for the other way of getting to the end.
        done = self.rail.all_passed
        self.progress.mark(self.lesson.key, total if done else min(step, total - 1), total)
        self.progressChanged.emit()

    def _on_finished(self) -> None:
        self.progress.mark(self.lesson.key, len(self.lesson.steps), len(self.lesson.steps))
        self.progressChanged.emit()
        self.lbl_title.setText(f"{self.lesson.title[language()]}    —  {tr('rail.finish')}")

    def _on_language(self, index: int) -> None:
        """Hand the pick up to the shell: it switches the editor, the rail and the wall's own picker together."""
        self.languageChanged.emit(str(self.cmb_language.itemData(index)))

    def retranslate(self) -> None:
        self.btn_back.setText(tr("rail.back"))
        self.lbl_title.setText(self.lesson.title[language()])
        self.editor.retranslate()                 # the page owns its editor: a shell switch has to reach it too
        self.rail.retranslate()

    def closeEvent(self, event) -> None:                 # closing the page must stop its worker thread
        self.editor.close()
        super().closeEvent(event)
