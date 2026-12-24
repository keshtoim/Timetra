from pathlib import Path

from tests.test_repo import RepoCase
from timetra.db.connection import connect
from timetra.db.repo import Repo
from timetra.services.workload import Draft, StaleDraft, lessons


class DraftTest(RepoCase):
    def setUp(self):
        super().setUp()
        self.key = (self.cls, self.subject, 0)
        self.path = Path(self.conn.execute('PRAGMA database_list').fetchone()[2])

    def test_partial(self):
        with self.conn:
            other = self.repo.save_subject(None, 'История', '', None, {5: 2})
            self.repo.add_lesson(self.ver, self.wl, 1, 1, self.slot, None)
        d = Draft(self.repo, self.ver)
        d.put(self.key, [None, '3'])
        new = (self.cls, other, 0)
        d.put(new, [self.teacher, '0,5'])
        d.templates['План'] = [[other, 0, '2']]
        d.save()
        ready, slots = d.preview()
        self.assertEqual((ready, slots), ({new}, []))
        with self.repo.exclusive_snapshot():
            d.apply(ready)
        other_conn = connect(self.path)
        self.addCleanup(other_conn.close)
        reopened = Draft(Repo(other_conn), self.ver)
        self.assertEqual(reopened.templates, d.templates)
        self.assertEqual(reopened.rows()[self.key], [None, '3'])
        self.assertEqual(reopened.live[self.key][1], '5')
        self.assertEqual(reopened.live[new][1], '0,5')
        self.assertEqual(len(self.repo.lessons(self.ver)), 1)
        backup = connect(Path(str(self.path) + '.before-load'))
        self.addCleanup(backup.close)
        self.assertEqual(len(Repo(backup).workload(self.ver)), 1)

    def test_groups_and_concurrent_edit(self):
        d = Draft(self.repo, self.ver)
        d.put(self.key, None)
        d.put((self.cls, self.subject, 1), [None, '2'])
        self.assertFalse(d.preview()[0])
        d.save()
        second = connect(self.path)
        self.addCleanup(second.close)
        with second:
            second.execute('UPDATE workload SET lessons_per_fortnight=8')
        with self.assertRaises(StaleDraft), self.repo.exclusive_snapshot():
            d.apply(set())
        self.assertEqual(Draft(self.repo, self.ver).problems()[self.key], 'Изменено извне')

    def test_hours(self):
        self.assertEqual([lessons(v) for v in ['2,5', '0.5', '1', '0', '-2', '1.2']], [5, 1, 2, 0, 0, 0])
