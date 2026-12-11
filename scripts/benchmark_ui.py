"""Замер интерфейса на тестовой школе: python -m scripts.benchmark_ui --runs 20."""

import argparse
import cProfile
import json
import pstats
import sys
import tempfile
from collections import Counter
from contextlib import closing
from math import ceil
from pathlib import Path
from statistics import median
from time import perf_counter

from timetra.db.connection import connect
from timetra.db.repo import Repo
from timetra.ui.app import App
from timetra.ui.dialogs import FormDialog
from timetra.ui.refs_screen import RefsScreen


def seed_school(repo):
    repo.ensure_defaults()
    version = repo.active_version_id()
    slots = [row["id"] for row in repo.slots(1)[:5]]
    with repo.conn:
        subjects = [repo.save_subject(None, f"Предмет {i + 1:02}", "", None, {}) for i in range(24)]
        teachers = [
            repo.save_teacher(
                None, f"Учитель {i + 1:02}", "Мария", "",
                (subjects[i % len(subjects)],) if i % 10 == 0 else (), ((5, slots[i % len(slots)]),),
            )
            for i in range(64)
        ]
        for i in range(22):
            repo.save_room(None, str(101 + i), 32, 1)
        rooms = [room["id"] for room in repo.rooms()]
        for i, room in enumerate(rooms):
            repo.save_class(None, i // 2 + 1, "АБ"[i % 2], 1, 5, 27, None, room)
        placements = []
        for i, school_class in enumerate(repo.classes()):
            class_id = school_class["id"]
            days = [
                (day, slot, (3 * day + n + i % 3) % len(subjects))
                for day in range(1, 6) for n, slot in enumerate(slots)
            ]
            for subject, count in Counter(index for _day, _slot, index in days).items():
                teacher = teachers[(2 * i + subject) % len(teachers)]
                repo.save_workload(None, class_id, subjects[subject], 0, teacher, 2 * count)
            placements.extend((class_id, day, slot, subjects[subject], rooms[i]) for day, slot, subject in days)
        workload = {(row["class_id"], row["subject_id"]): row["id"] for row in repo.workload(version)}
        for class_id, day, slot, subject_id, room in placements:
            for week in (1, 2):
                repo.add_lesson(version, workload[class_id, subject_id], week, day, slot, room)
    return teachers[0], len(placements) * 2


def measure(actions, conn, runs, profile):
    readings = {name: [] for name in actions}
    for _ in range(runs + 1):
        for name, action in actions.items():
            start = perf_counter()
            resets = action()
            readings[name].append((perf_counter() - start) * 1000)
            resets()
    results = {}
    for name, action in actions.items():
        statements = []
        conn.set_trace_callback(statements.append)
        try:
            reset = action()
        finally:
            conn.set_trace_callback(None)
        reset()
        first, *warm = readings[name]
        results[name] = {
            "first_ms": round(first, 1),
            "median_ms": round(median(warm), 1),
            "p95_ms": round(sorted(warm)[ceil(0.95 * len(warm)) - 1], 1),
            "sql_statements": len(statements),
        }
        if profile:
            profiler = cProfile.Profile()
            profiler.runcall(action)()
            print(f"\n{name}", file=sys.stderr)
            pstats.Stats(profiler, stream=sys.stderr).strip_dirs().sort_stats("cumulative").print_stats(16)
    return results


def benchmark(runs, profile):
    with tempfile.TemporaryDirectory(prefix="timetra-bench-") as tmp, closing(connect(Path(tmp) / "school.db")) as conn:
        teacher_id, lesson_count = seed_school(Repo(conn))
        started = perf_counter()
        app = App(conn, Path(tmp) / "settings.json")
        try:
            app.update()
            startup_ms = round((perf_counter() - started) * 1000, 1)
            RefsScreen.tab = "teachers"

            def screen(key):
                app.go(key)
                app.update_idletasks()
                return lambda: None

            def teacher_form():
                # Измеряем диалог отдельно от перехода в справочники.
                app.current_screen.edit(teacher_id)
                app.update_idletasks()
                form = next(w for w in app.winfo_children() if isinstance(w, FormDialog))

                def reset():
                    form.destroy()
                    app.update_idletasks()

                return reset

            actions = {
                "schedule": lambda: screen("schedule"),
                "check": lambda: screen("check"),
                "teachers": lambda: screen("refs"),
                "teacher_form": teacher_form,
            }
            return {
                "lessons": lesson_count, "runs": runs, "app_init_ms": startup_ms,
                "scenarios": measure(actions, conn, runs, profile),
            }
        finally:
            app.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=20, help="Число повторов после первого замера")
    parser.add_argument("--profile", action="store_true", help="Добавить cProfile для каждого сценария в stderr")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs должен быть не меньше 1")
    print(json.dumps(benchmark(args.runs, args.profile), indent=2))


if __name__ == "__main__":
    main()
