import tkinter as tk
import unittest
from time import monotonic, sleep

from timetra.ui.import_loading import ImportLoading


class ImportLoadingTest(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def wait_for(self, condition):
        deadline = monotonic() + 2
        while not condition():
            self.assertLess(monotonic(), deadline, "Анимация не обновилась")
            self.root.update()
            sleep(0.01)

    def test_small_shows_only_loading_with_changing_dots(self):
        widget = ImportLoading(self.root, "план.xlsx")
        self.assertIsInstance(widget, tk.Frame)
        label, = widget.winfo_children()
        initial = label.cget("text")
        self.assertRegex(initial, r"^Загрузка\.{0,3}$")
        self.wait_for(lambda: label.cget("text") != initial)
        self.assertRegex(label.cget("text"), r"^Загрузка\.{0,3}$")
        self.assertNotEqual(initial, label.cget("text"))

    def test_parent_destruction_removes_pending_animation(self):
        parent = tk.Frame(self.root)
        before = set(self.root.tk.call("after", "info"))
        ImportLoading(parent, "план.xlsx")
        pending = set(self.root.tk.call("after", "info")) - before
        self.assertTrue(pending)
        parent.destroy()
        self.assertTrue(pending.isdisjoint(self.root.tk.call("after", "info")))

    def labels(self, widget):
        return [w.cget("text") for w in widget.winfo_children() if isinstance(w, tk.Label)]

    def test_promotion_shows_latest_stage_without_duplicating_widgets_or_timers(self):
        widget = ImportLoading(self.root, "план.xlsx")
        widget.set_stage("Проверяем строки")
        self.assertNotIn("Проверяем строки", self.labels(widget))
        widget.set_large()
        children = widget.winfo_children()
        timers = self.root.tk.call("after", "info")
        widget.set_large()
        self.assertEqual(children, widget.winfo_children())
        self.assertEqual(timers, self.root.tk.call("after", "info"))
        self.assertIn("план.xlsx", self.labels(widget))
        self.assertIn("Проверяем строки", self.labels(widget))
        widget.set_stage("Записываем уроки")
        self.assertIn("Записываем уроки", self.labels(widget))
        self.assertNotIn("Проверяем строки", self.labels(widget))

    def test_large_starts_with_real_stage_and_moving_timetable_card(self):
        widget = ImportLoading(self.root, "план.xlsx", large=True)
        self.assertIn("Читаем файл", self.labels(widget))
        canvas, = (w for w in widget.winfo_children() if isinstance(w, tk.Canvas))
        items = canvas.find_all()
        self.assertGreater(len(items), 1)
        initial = [canvas.coords(i) for i in items]
        self.wait_for(lambda: [canvas.coords(i) for i in items] != initial)
        self.assertEqual(items, canvas.find_all())
