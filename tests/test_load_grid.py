from PySide6.QtWidgets import QApplication

from tests.test_repo import RepoCase
from timetra.qt.load_grid import CLASS, LIST, MATRIX, TEACHER, TEMPLATE, LoadGrid
from timetra.services.workload import Draft


class GridTest(RepoCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_views(self):
        d = Draft(self.repo, self.ver)
        grid = LoadGrid(d)
        self.addCleanup(grid.deleteLater)
        grid.populate(MATRIX, None, False, list(d.classes))
        grid.entry(0, 0).setText('2,5')
        grid.populate(CLASS, self.cls)
        self.assertEqual(grid.total(), '2,5')
        grid.populate(TEACHER, self.teacher)
        self.assertEqual(grid.total(), '2,5')
        grid.populate(LIST, None)
        self.assertEqual(grid.entry(0, 2).text(), '0 из 5')
        grid.populate(TEMPLATE, 'План')
        grid.change([(0, 0, '4')])
        self.assertEqual(d.templates['План'], [[self.subject, 0, '4']])
        self.assertEqual(self.repo.workload(self.ver)[0]['lessons_per_fortnight'], 10)
