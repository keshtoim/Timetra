import sqlite3
import threading
import tkinter as tk
from contextlib import closing
from unittest.mock import patch

from tests.test_ui import UiCase
from timetra.io.tables import write_workbook
from timetra.ui import exchange_screen as exchange


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


class ImportJobsTest(UiCase):
    def setUp(self):
        super().setUp()
        self.app.exchange_state.direction = 'import'
        self.app.exchange_state.import_kind = exchange.ALL
        self.app.go('exchange')
        self.path = self.tmp / 'school.xlsx'
        write_workbook(self.path, [
            ('Предметы', ['Название'], [['Химия']]),
            ('Учителя', ['Фамилия', 'Имя', 'Предметы'],
             [[f'Учитель{i}', 'Анна', 'Химия'] for i in range(500)] + [['', 'Ошибка', 'Химия']]),
        ])

    def run_responsive(self, name, action):
        original = getattr(exchange, name)
        started, tick = threading.Event(), threading.Event()
        seen = []

        def checked(repo, *args):
            seen.append((threading.current_thread(), repo.conn))
            started.set()
            tick.wait(1)
            return original(repo, *args)

        def heartbeat():
            if not started.is_set():
                self.app.after(5, heartbeat)
                return
            if self.app.grab_current() is not None:
                tick.set()

        self.app.after(1, heartbeat)
        with patch.object(exchange, name, checked):
            action()
        self.assertIsNot(seen[0][0], threading.current_thread())
        self.assertIsNot(seen[0][1], self.conn)
        self.assertTrue(tick.is_set(), 'Tk must dispatch events with a local grab while the worker runs')
        self.assertIsNone(self.app.grab_current())

    def test_preview_dispatches_tk_events_while_parsing(self):
        self.run_responsive('preview_workbook', lambda: self.app.current_screen.load_file(self.path))
        self.assertEqual(self.app.repo.teachers(), [])
        results = self.app.exchange_state.results
        assert results is not None
        self.assertEqual([len(rows) for _, rows in results], [1, 501])

    def test_confirm_reparses_linked_sheets_off_thread_and_undo_persists(self):
        self.app.current_screen.load_file(self.path)
        self.run_responsive('import_workbook', self.app.current_screen.apply_import)
        self.assertEqual(self.conn.execute('SELECT COUNT(*) FROM teacher_subjects').fetchone()[0], 500)
        messages = [w.cget('text') for w in self.app.toast_box.winfo_children()]
        self.assertIn('Загружено строк: 501', messages)
        self.assertEqual(len(self.app.undo_stack), 1)
        self.app.undo()
        with closing(sqlite3.connect(self.tmp / 't.db')) as reopened:
            self.assertEqual(reopened.execute('SELECT COUNT(*) FROM teachers').fetchone()[0], 0)
            self.assertEqual(reopened.execute('SELECT COUNT(*) FROM subjects').fetchone()[0], 0)

    def test_undo_preserves_another_connections_commit_after_import(self):
        self.app.current_screen.load_file(self.path)
        self.app.current_screen.apply_import()
        with closing(sqlite3.connect(self.tmp / 't.db')) as other:
            with other:
                other.execute("INSERT INTO subjects (name) VALUES ('Физика')")
            self.app.undo()
            self.assertEqual(set(other.execute('SELECT name FROM subjects')), {('Химия',), ('Физика',)})
        messages = [w.cget('text') for w in self.app.toast_box.winfo_children()]
        self.assertTrue(any('измен' in message and 'отмен' in message.lower() for message in messages))

    def test_undo_import_then_previous_local_edit(self):
        self.app.mutate('ok', lambda: self.app.repo.save_room(None, '101', 30, 1))
        self.app.current_screen.load_file(self.path)
        self.app.current_screen.apply_import()
        self.app.undo()
        self.assertEqual(len(self.app.repo.rooms()), 1)
        self.app.undo()
        with closing(sqlite3.connect(self.tmp / 't.db')) as other:
            self.assertEqual(other.execute('SELECT count(*) FROM classrooms').fetchone()[0], 0)

    def test_external_edit_between_actions_cannot_be_undone(self):
        self.app.mutate('ok', lambda: self.app.repo.save_room(None, '101', 30, 1))
        with closing(sqlite3.connect(self.tmp / 't.db')) as other:
            with other:
                other.execute("INSERT INTO subjects (name) VALUES ('Физика')")
            self.app.current_screen.load_file(self.path)
            self.app.current_screen.apply_import()
            self.app.undo()
            self.app.undo()
            self.assertEqual(other.execute('SELECT name FROM subjects').fetchall(), [('Физика',)])
            self.assertEqual(other.execute('SELECT number FROM classrooms').fetchall(), [('101',)])

    def test_failure_on_second_sheet_rolls_back_and_keeps_preview(self):
        self.app.current_screen.load_file(self.path)
        self.conn.execute("CREATE TRIGGER stop BEFORE INSERT ON teachers BEGIN SELECT RAISE(ABORT, 'test failure'); END")
        with patch.object(exchange, 'info_dialog') as error:
            self.app.current_screen.apply_import()
        self.assertEqual(self.app.repo.subjects(), [])
        self.assertEqual(self.app.repo.teachers(), [])
        self.assertEqual(self.app.undo_stack, [])
        self.assertIsNotNone(self.app.exchange_state.results)
        self.assertIn('test failure', error.call_args.args[-1])
        self.assertIsNone(self.app.grab_current())

    def test_large_file_picker_shows_confirmation_and_last_page_error(self):
        self.app.geometry('900x560')
        long_path = self.path.with_name('Школьное расписание ' * 5 + '.xlsx')
        self.path.rename(long_path)
        with patch.object(exchange.filedialog, 'askopenfilename', return_value=str(long_path)):
            self.app.current_screen.choose_file()
        self.app.update()
        screen = self.app.current_screen

        def button(text):
            return next(w for w in descendants(screen) if isinstance(w, exchange.Btn)
                        and w.parts[-1].cget('text') == text)

        confirm = button('Загрузить строк: 501')
        self.assertTrue(confirm.winfo_ismapped())
        self.assertGreaterEqual(confirm.winfo_width(), confirm.winfo_reqwidth())
        self.assertGreaterEqual(confirm.winfo_rootx(), screen.winfo_rootx())
        self.assertLessEqual(confirm.winfo_rootx() + confirm.winfo_width(), screen.winfo_rootx() + screen.winfo_width())
        self.assertLessEqual(confirm.winfo_rooty() + confirm.winfo_height(), screen.winfo_rooty() + screen.winfo_height())
        self.assertFalse(any(isinstance(w, exchange.Scroll) and str(confirm).startswith(str(w) + '.')
                             for w in descendants(screen)))
        labels = [w for w in descendants(screen) if isinstance(w, tk.Label)]
        self.assertLess(sum(w.cget('text') == 'Будет добавлено' for w in labels), 100)
        button('В конец')._click()
        self.assertTrue(any(isinstance(w, tk.Label) and 'Не заполнено: Фамилия' in w.cget('text')
                            for w in descendants(screen)))
        self.assertEqual(self.app.repo.teachers(), [])
