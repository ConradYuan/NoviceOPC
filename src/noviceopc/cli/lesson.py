"""``noviceopc lesson``: list the learning library, or walk a lesson headless and report every step.

This is the CLI face of :mod:`noviceopc.lessons`; the GUI will drive the same catalogue from its own step rail. Exit
codes follow the project: 0 when every check passed, 2 for bad input (unknown lesson, both a key and --all), and 3
when the lesson ran but a check did not pass -- the same "it finished, but not successfully" meaning that ``opc``
gives a saturated correction.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from ..lessons import LESSONS, LIBRARY, Lesson, LessonRun, StepResult, lesson_by_key
from ..preview import TIERS


def _list(lang: str) -> None:
    for shelf in LIBRARY:
        print(f"{shelf.key}: {shelf.title[lang]}")
        print(f"  {shelf.summary[lang]}")
        for lesson in shelf.lessons:
            print(f"  {lesson.key:<14} {lesson.level:<9} {lesson.minutes:>2} min  {len(lesson.steps)} steps  "
                  f"case {lesson.case}")
            print(f"  {'':<14} {lesson.title[lang]} / {lesson.title['en' if lang == 'zh' else 'zh']}")
            print(f"  {'':<14} panels {', '.join(lesson.all_panels)}")
        print()


def _run(lesson: Lesson, quality: str, lang: str, brief: bool) -> tuple[bool, list[StepResult]]:
    header = (f"[{lesson.key}] {lesson.title[lang]}  ({lesson.level}, {lesson.minutes} min, case {lesson.case}, "
              f"panels {', '.join(lesson.all_panels)})")
    print(header)
    run = LessonRun(lesson, TIERS[quality])
    results = run.run()
    for step, result in zip(lesson.steps, results, strict=True):
        mark = "ok  " if result.ok else "FAIL"
        print(f"  {result.index}/{len(lesson.steps)}  {step.title[lang]}")
        if not brief:
            print(f"        {step.body[lang]}")
        print(f"        {f'{result.action} · {result.check}':<34} {mark}  {result.detail}")
        print(f"        epe rms {result.numbers['epe_rms']} nm  max {result.numbers['epe_max']} nm  "
              f"threshold {result.numbers['threshold']}  moved {result.numbers['moved']}")
    passed = all(r.ok for r in results)
    print(f"  {'passed' if passed else 'incomplete'}: {sum(r.ok for r in results)}/{len(results)} checks in "
          f"{run.seconds:.1f} s (build {run.build_seconds:.1f} s)\n")
    return passed, results


def _report(path: str, quality: str, entries: list[tuple[Lesson, list[StepResult]]]) -> None:
    payload = {"version": 1, "quality": quality,
               "passed": all(all(r.ok for r in results) for _, results in entries),
               "lessons": [{"key": lesson.key, "case": lesson.case, "node": lesson.node,
                            "panels": list(lesson.all_panels),
                            "steps": [r.as_dict() for r in results]} for lesson, results in entries]}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="noviceopc lesson", description="List the learning library or run a lesson.")
    ap.add_argument("key", nargs="?", help="lesson key (default: list the library); "
                                           + ", ".join(lesson.key for lesson in LESSONS))
    ap.add_argument("--all", action="store_true", help="run every lesson")
    ap.add_argument("--quality", default="standard", choices=sorted(TIERS), help="preview quality tier")
    ap.add_argument("--lang", default="en", choices=("en", "zh"), help="language of the printed prose")
    ap.add_argument("--brief", action="store_true", help="print the checks only, without the step prose")
    ap.add_argument("--report", help="write a JSON report of the run")
    args = ap.parse_args(argv)

    if args.key is None and not args.all:
        _list(args.lang)
        return 0
    if args.key is not None and args.all:
        ap.error("give either a lesson key or --all, not both")

    lessons: list[Lesson]
    if args.all:
        lessons = list(LESSONS)
    else:
        key = args.key or ""                # never empty here: the listing branch above returned without one
        try:
            lessons = [lesson_by_key(key)]
        except KeyError as exc:
            print(exc.args[0], file=sys.stderr)
            return 2

    entries: list[tuple[Lesson, list[StepResult]]] = []
    ok = True
    for lesson in lessons:
        passed, results = _run(lesson, args.quality, args.lang, args.brief)
        entries.append((lesson, results))
        ok = ok and passed

    if args.report:
        _report(args.report, args.quality, entries)
    return 0 if ok else 3
