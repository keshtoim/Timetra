import json
from collections import defaultdict
from pathlib import Path


class StaleDraft(ValueError):
    pass


def lessons(text):
    whole, _, fraction = text.strip().replace(',', '.').partition('.')
    if not whole.isdecimal() or len(whole) > 8 or fraction.rstrip('0') not in ('', '5'):
        return 0
    return 2 * int(whole) + bool(fraction.rstrip('0'))


def weekly(count):
    return f'{count / 2:g}'.replace('.', ',') if count else ''


class Draft:
    def __init__(self, repo, version):
        self.repo = repo
        self.conn = repo.conn
        self.live = {(r['class_id'], r['subject_id'], r['subgroup']):
                     [r['teacher_id'], weekly(r['lessons_per_fortnight']), r['id']]
                     for r in repo.workload(version)}
        self.classes = {r['id']: r['name'] for r in repo.classes()}
        self.subjects = {r['id']: r['name'] for r in repo.subjects()}
        self.teachers = {r['id']: f"{r['short']} · {r['id']}" for r in repo.teachers()}
        self.changes = {}
        self.templates = {}
        last = self.conn.execute('SELECT id,data FROM workload_drafts ORDER BY id DESC LIMIT 1').fetchone()
        self.revision = last[0] if last else 0
        if last:
            self.restore(last[1])
        self.saved = self.dump()
        self.digest = repo.snapshot_digest()

    def dump(self, exclude=()):
        return json.dumps([[(*key, base, row) for key, (base, row) in self.changes.items() if key not in exclude],
                           self.templates], ensure_ascii=False)

    def restore(self, data):
        rows, self.templates = json.loads(data)
        self.changes = {(c, s, g): (base, row) for c, s, g, base, row in rows}

    def rows(self):
        result = {key: value[:2] for key, value in self.live.items()}
        for key, (_, row) in self.changes.items():
            if row is None:
                result.pop(key, None)
            else:
                result[key] = row
        return result

    def put(self, key, row):
        base = self.changes[key][0] if key in self.changes else self.live.get(key)
        if row == (base[:2] if base else None):
            self.changes.pop(key, None)
        else:
            self.changes[key] = base, row

    def problems(self):
        errors = {}
        groups = defaultdict(set)
        for key, (teacher, hours) in self.rows().items():
            c, s, g = key
            groups[c, s].add(g)
            if c not in self.classes or s not in self.subjects:
                errors[key] = 'Нет в справочнике'
            elif not teacher:
                errors[key] = 'Без учителя'
            elif teacher not in self.teachers:
                errors[key] = 'Неизвестный учитель'
            elif not hours:
                errors[key] = 'Без часов'
            elif not lessons(hours):
                errors[key] = 'Шаг 0,5, больше нуля'
        for key, (base, _) in self.changes.items():
            if base != self.live.get(key):
                errors[key] = 'Изменено извне'
            elif 0 in groups[key[:2]] and len(groups[key[:2]]) > 1:
                errors[key] = 'Есть и класс, и группы'
        return errors

    def preview(self):
        errors = self.problems()
        blocked = {key[:2] for key in errors}
        ready = {key for key in self.changes if key[:2] not in blocked}
        affected = {self.live[key][2]: key for key in ready if key in self.live}
        slots = [(affected[r[0]], *r[1:]) for r in self.conn.execute('''
            SELECT workload_id,v.name,week_type_id,weekday_id,l.number FROM schedule a
            JOIN schedule_versions v ON v.id=a.version_id JOIN lesson_slots l ON l.id=a.lesson_slot_id
        ''') if r[0] in affected]
        return ready, slots

    def _write(self, data):
        current = self.conn.execute('SELECT coalesce(max(id),0) FROM workload_drafts').fetchone()[0]
        if current != self.revision:
            raise StaleDraft('Черновик сохранён в другом окне. Изменения не записаны.')
        revision = self.conn.execute('INSERT INTO workload_drafts(data) VALUES (?)', (data,)).lastrowid
        self.conn.execute('DELETE FROM workload_drafts WHERE id <= ?', (revision - 30,))
        return revision

    def save(self):
        data = self.dump()
        if data == self.saved:
            return
        with self.repo.exclusive_snapshot():
            if self.repo.snapshot_digest() != self.digest:
                raise StaleDraft('База изменилась в другом окне. Запись остановлена.')
            revision = self._write(data)
            self.conn.commit()
            self.digest = self.repo.snapshot_digest()
        self.saved, self.revision = data, revision

    def apply(self, ready):
        # Вызывается внутри App.mutate под эксклюзивной блокировкой.
        if self.repo.snapshot_digest() != self.digest or self.saved != self.dump() or ready != self.preview()[0]:
            raise StaleDraft('Данные изменились. Обновите предпросмотр.')
        path = self.conn.execute('PRAGMA database_list').fetchone()[2]
        if path:
            target = Path(path + '.before-load')
            temp = target.with_suffix('.before-load.tmp')
            temp.write_bytes(self.repo.snapshot())
            temp.replace(target)
        for key in ready:
            base, row = self.changes[key]
            if row is None:
                self.repo.delete_workload(base[2])
            else:
                self.repo.save_workload(base[2] if base else None, *key, row[0], lessons(row[1]))
        self._write(self.dump(ready))
