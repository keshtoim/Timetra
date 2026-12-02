# Timetra

Timetra — настольное приложение для составления школьного расписания на Windows. Базовое расписание повторяется по чётным и нечётным неделям. Если учитель заболел или урок нужно перенести, изменение можно внести только на нужную дату, не перестраивая остальные недели.

## Как запустить

1. На странице [релизов Timetra](https://github.com/keshtoim/Timetra/releases) скачайте ZIP-архив для Windows x64, а не архив исходного кода.
2. Распакуйте архив целиком и запустите `Timetra.exe`. Папка `_internal` должна оставаться рядом с программой. Устанавливать Python отдельно не нужно.
3. При первом запуске приложение создаст локальную базу. Расписание хранится в `%LOCALAPPDATA%\Timetra\timetra.db`, настройки — в `settings.json` в той же папке. Для резервной копии закройте приложение и скопируйте эту папку.

## От справочников до расписания

| Раздел | Что в нём делать |
| --- | --- |
| **Справочники** | Добавьте кабинеты, предметы, учителей и классы. Укажите смены, звонки и время, когда учитель не может вести урок. |
| **Нагрузка** | Назначьте предмет и учителя классу или подгруппе. Число уроков задаётся **за две недели**, а не за одну. |
| **Расписание** | Расставьте уроки вручную или воспользуйтесь автоматической расстановкой. Работайте с вариантами расписания, не смешивая их между собой. |
| **Проверка** | Найдите накладки у классов, учителей и кабинетов и вернитесь к соответствующему уроку в сетке. |
| **Замены** | На конкретную дату замените учителя, предмет или кабинет, перенесите или отмените урок либо добавьте новый. Результат виден в расписании на вкладке **«На дату»**. |

### Если данные уже есть в Excel

В разделе **«Импорт и экспорт» → «Загрузить из файла»** скачайте шаблон. Для нескольких связанных таблиц выберите **«Всё сразу: один файл .xlsx»**: приложение разберёт листы в порядке зависимостей. Перед записью проверьте предпросмотр и нажмите **«Загрузить строк: N»**. Строки с ошибками не будут загружены.

При загрузке отдельных файлов соблюдайте порядок: **кабинеты → предметы → учителя → классы → звонки → нагрузка → расписание**. Для отдельных таблиц доступны XLSX, XLS, CSV и TXT. Для печати или передачи готового расписания выберите экспорт **«Общее расписание школы: сетка .xlsx»**. Такая сетка содержит уроки, но не заменяет резервную копию базы.

## Схема базы данных

```mermaid
erDiagram
  grades ||--o{ grade_load_limits : "лимит"
  grades ||--o{ classes : "параллель"
  grades ||--o{ subject_difficulty : "параллель"
  subjects ||--o{ subject_difficulty : "балл"
  subjects ||--o{ teacher_subjects : "предмет"
  teachers ||--o{ teacher_subjects : "может вести"
  teachers |o--o{ classes : "классрук"
  shifts ||--o{ classes : "смена"
  shifts ||--o{ lesson_slots : "звонки"
  classrooms |o--o{ classes : "свой кабинет"
  room_types |o--o{ subjects : "нужен кабинет"
  room_types ||--o{ classrooms : "тип"
  teachers ||--o{ teacher_unavailability : "не может"
  weekdays ||--o{ teacher_unavailability : "день"
  lesson_slots ||--o{ teacher_unavailability : "урок"
  classes ||--o{ workload : "класс"
  subjects ||--o{ workload : "предмет"
  teachers ||--o{ workload : "ведёт"
  workload ||--o{ schedule : "ставится"
  schedule_versions ||--o{ schedule : "вариант"
  week_types ||--o{ schedule : "неделя"
  weekdays ||--o{ schedule : "день"
  lesson_slots ||--o{ schedule : "номер урока"
  classrooms |o--o{ schedule : "кабинет"
  schedule ||--o{ substitutions : "замена на дату"
  teachers |o--o{ substitutions : "заменяющий"
  subjects |o--o{ substitutions : "другой предмет"
  classrooms |o--o{ substitutions : "другой кабинет"
  lesson_slots |o--o{ substitutions : "перенос"
  schedule_versions ||--o{ extra_lessons : "вариант"
  week_types ||--o{ extra_lessons : "неделя"
  lesson_slots ||--o{ extra_lessons : "номер урока"
  classes ||--o{ extra_lessons : "класс"
  subjects ||--o{ extra_lessons : "предмет"
  teachers ||--o{ extra_lessons : "ведёт"
  classrooms |o--o{ extra_lessons : "кабинет"

  grades {
    int number PK
    int max_daily_lessons "может быть пустым"
  }
  grade_load_limits {
    int grade PK,FK
    int study_days PK
    int max_weekly_hours
  }
  classes {
    int id PK
    int grade FK,UK
    text letter UK
    int shift_id FK
    int study_days "5 или 6"
    int students_count "может быть пустым"
    int class_teacher_id FK "может быть пустым"
    int home_classroom_id FK "может быть пустым"
  }
  subjects {
    int id PK
    text name UK
    text short_name "может быть пустым"
    int required_room_type_id FK "может быть пустым"
  }
  subject_difficulty {
    int subject_id PK,FK
    int grade PK,FK
    int score
  }
  teachers {
    int id PK
    text last_name
    text first_name
    text patronymic "может быть пустым"
  }
  teacher_subjects {
    int teacher_id PK,FK
    int subject_id PK,FK
  }
  teacher_unavailability {
    int teacher_id PK,FK
    int weekday_id PK,FK
    int lesson_slot_id PK,FK
  }
  shifts {
    int id PK
    text name UK
  }
  lesson_slots {
    int id PK
    int shift_id FK,UK
    int number UK
    text starts_at "ЧЧ:ММ, может быть пустым"
    text ends_at "ЧЧ:ММ, может быть пустым"
  }
  room_types {
    int id PK
    text name UK
  }
  classrooms {
    int id PK
    text number UK
    int capacity "может быть пустым"
    int room_type_id FK
  }
  week_types {
    int id PK
    text name UK "нечётная, чётная"
  }
  weekdays {
    int id PK "ISO: 1 = понедельник"
    text name UK
  }
  workload {
    int id PK
    int class_id FK,UK
    int subject_id FK,UK
    int subgroup UK "0 = весь класс"
    int teacher_id FK
    int lessons_per_fortnight
  }
  schedule_versions {
    int id PK
    text name UK
    text created_at
    int is_active "не больше одного активного"
  }
  schedule {
    int id PK
    int version_id FK,UK
    int workload_id FK,UK
    int week_type_id FK,UK
    int weekday_id FK,UK
    int lesson_slot_id FK,UK
    int classroom_id FK "может быть пустым"
  }
  substitutions {
    int id PK
    int schedule_id FK,UK
    text lesson_date UK "ГГГГ-ММ-ДД"
    int teacher_id FK "пусто = без изменений"
    int subject_id FK "пусто = без изменений"
    int classroom_id FK "пусто = без изменений"
    int lesson_slot_id FK "пусто = без переноса"
    int is_cancelled
    text note
  }
  extra_lessons {
    int id PK
    int version_id FK
    text lesson_date "ГГГГ-ММ-ДД"
    int week_type_id FK
    int lesson_slot_id FK
    int class_id FK
    int subgroup "0 = весь класс"
    int subject_id FK
    int teacher_id FK
    int classroom_id FK "может быть пустым"
    text note
  }
```

`PK` — первичный ключ, `FK` — внешний, `UK` — ограничение уникальности. Например, у замены уникальна **пара** «урок расписания + дата», а не дата сама по себе.

- **`workload` → `schedule`**: нагрузка определяет, кто, кому и какой предмет ведёт; запись расписания назначает этому уроку вариант, тип недели, день, звонок и кабинет.
- **`schedule` → `substitutions`**: изменение на дату ссылается на исходный урок. Можно заменить учителя, предмет, кабинет или звонок либо отметить отмену.
- **`extra_lessons`**: дополнительный урок относится к дате и варианту расписания, но не требует исходного урока в недельной сетке.

Определения таблиц, ограничений и триггеров: [основная схема](timetra/db/schema.sql), [замены](timetra/db/substitutions.sql), [переносы и дополнительные уроки](timetra/db/day_changes.sql). Другие диаграммы проекта собраны в [документации по архитектуре](docs/diagrams.ru.md).

## Запуск из исходников

Из корня репозитория в PowerShell (Windows, Python 3.11 или новее):

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m timetra.main
```

Для проверки и сборки:

```powershell
.\.venv\Scripts\python.exe -m unittest discover
.\build.ps1
```

Результат сборки — папка `dist\Timetra\` с `Timetra.exe` и его зависимостями.
