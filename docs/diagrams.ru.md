# Timetra — диаграммы

English version: [diagrams.en.md](diagrams.en.md)

## 1. Архитектура системы

Настольное приложение для Windows: один процесс, интерфейс на tkinter, данные в локальной базе SQLite. Сервера и сети нет.

```mermaid
flowchart TB
    user(["Завуч / составитель расписания"])

    subgraph ui["Интерфейс — timetra/ui (tkinter)"]
        app["App<br/>главное окно, боковое меню,<br/>уведомления, отмена действий"]
        screens["Экраны:<br/>Расписание · Замены · Проверка · Нагрузка<br/>Справочники · Импорт и экспорт · Настройки · С чего начать"]
        widgets["ScheduleGrid, диалоги, виджеты,<br/>тема оформления"]
    end

    subgraph services["Логика — timetra/services"]
        autoplace["autoplace<br/>автосоставление по баллам сложности"]
        checks["checks<br/>накладки и предупреждения"]
        subst["substitutions<br/>замены, переносы, доп. уроки на дату"]
        sanpin["sanpin<br/>баллы сложности СанПиН"]
    end

    subgraph io["Обмен файлами — timetra/io"]
        exchange["exchange<br/>справочники и нагрузка листами книги"]
        grid["grid<br/>общее расписание сеткой"]
        tables["tables<br/>чтение и запись .xlsx / .xls / .csv"]
    end

    subgraph data["Данные — timetra/db"]
        repo["Repo<br/>все SQL-запросы, снимки базы"]
        conn["connection<br/>создание и дополнение схемы"]
        db[("SQLite timetra.db<br/>таблицы, представления,<br/>триггеры занятости кабинетов")]
    end

    files[/"Файлы Excel и CSV"/]
    settings[/"settings.json"/]

    user --> app
    app --> screens --> widgets
    app -- "mutate: снимок + транзакция" --> repo
    screens --> services
    screens --> io
    services --> repo
    io --> repo
    exchange --> tables
    grid --> tables
    tables <--> files
    repo --> db
    conn --> db
    app <--> settings
```

Ключевые решения:

- Каждое изменение данных идёт через `App.mutate`: перед транзакцией делается снимок всей базы (`Repo.snapshot`), поэтому отмена — это восстановление снимка, до 30 шагов.
- Запрет одного кабинета на двух уроках одновременно проверяется триггерами в БД, а не только в интерфейсе.
- База и настройки лежат в `%LOCALAPPDATA%\Timetra`: в каталог программы обычному пользователю писать нельзя.

## 2. ER-диаграмма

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

Помимо таблиц в схеме есть представления `schedule_view`, `simultaneous_lessons`, `schedule_conflicts`, `daily_difficulty` и триггеры занятости кабинета для `schedule`, `substitutions` и `extra_lessons`.

## 3. Диаграмма классов (доменная модель)

```mermaid
classDiagram
    direction LR

    class Teacher {
        фамилия
        имя
        отчество
        предметы: Subject[*]
        недоступность: день и урок[*]
    }
    class SchoolClass {
        параллель: 1..11
        буква
        учебных дней: 5 или 6
        учеников
    }
    class Subject {
        название
        короткое название
        баллы сложности по параллелям
    }
    class Classroom {
        номер
        вместимость
    }
    class RoomType {
        название
    }
    class Shift {
        название
    }
    class LessonSlot {
        номер
        начало
        конец
        пересекается(other) bool
    }
    class Workload {
        подгруппа: 0 = весь класс
        уроков за две недели
    }
    class ScheduleVersion {
        название
        активный
        копировать(name) ScheduleVersion
    }
    class Lesson {
        неделя: нечётная или чётная
        день недели
    }
    class Substitution {
        дата
        отменён
        примечание
    }
    class ExtraLesson {
        дата
        подгруппа
        примечание
    }

    SchoolClass "*" --> "1" Shift
    SchoolClass "*" --> "0..1" Teacher : классный руководитель
    SchoolClass "*" --> "0..1" Classroom : свой кабинет
    Classroom "*" --> "1" RoomType
    Subject "*" --> "0..1" RoomType : нужен кабинет
    LessonSlot "*" --> "1" Shift

    Workload "*" --> "1" SchoolClass
    Workload "*" --> "1" Subject
    Workload "*" --> "1" Teacher

    ScheduleVersion "1" *-- "*" Lesson
    Lesson "*" --> "1" Workload
    Lesson "*" --> "1" LessonSlot
    Lesson "*" --> "0..1" Classroom

    Lesson "1" *-- "*" Substitution : по датам
    Substitution ..> Teacher : другой учитель
    Substitution ..> Subject : другой предмет
    Substitution ..> Classroom : другой кабинет
    Substitution ..> LessonSlot : перенос

    ScheduleVersion "1" *-- "*" ExtraLesson
    ExtraLesson "*" --> "1" SchoolClass
    ExtraLesson "*" --> "1" Subject
    ExtraLesson "*" --> "1" Teacher
    ExtraLesson "*" --> "1" LessonSlot
    ExtraLesson "*" --> "0..1" Classroom
```

`Lesson` — запись таблицы `schedule`, `SchoolClass` — таблица `classes`. Замена хранит только отличия от расписания: незаполненные поля берутся из урока.

## 4. Диаграмма деятельности (жизненный цикл замены урока)

Обращение в Timetra — изменение урока на конкретную дату: замена учителя, предмета или кабинета, перенос, отмена.

```mermaid
flowchart TD
    start(("Начало")) --> open["Открыть экран «Замены»"]
    open --> date["Выбрать дату"]
    date --> sunday{"Воскресенье?"}
    sunday -- да --> empty["Уроков нет"] --> finish(("Конец"))
    sunday -- нет --> load["Показать уроки дня:<br/>неделя по чётности даты,<br/>расписание + замены + доп. уроки"]
    load --> pick["Выбрать урок"]
    pick --> dialog["Диалог «Замена урока»:<br/>свободные учителя в начале списка"]
    dialog --> edit["Изменить учителя, предмет,<br/>кабинет, номер урока<br/>или отметить «Урока не будет»"]
    edit --> cancelled{"Урок отменён?"}
    cancelled -- да --> diff
    cancelled -- нет --> check["Проверка на дату:<br/>кабинет, учитель, класс,<br/>недоступность, предмет учителя"]
    check --> busy{"Кабинет занят?"}
    busy -- да --> blocked["Сохранение запрещено,<br/>показать причину"] --> edit
    busy -- нет --> warn["Показать предупреждения<br/>или «Накладок нет»"]
    warn --> decide{"Сохранить?"}
    decide -- "нет, исправить" --> edit
    decide -- "отмена" --> finish
    decide -- да --> diff["Оставить только отличия<br/>от расписания"]
    diff --> nochange{"Отличий нет?"}
    nochange -- "да, замены не было" --> finish
    nochange -- "да, замена была" --> remove["Удалить замену"]
    nochange -- нет --> save["Сохранить замену"]
    save --> tx["App.mutate: снимок базы,<br/>транзакция, триггеры БД"]
    remove --> tx
    tx --> ok{"Ошибка целостности?"}
    ok -- да --> err["Понятное сообщение об ошибке"] --> edit
    ok -- нет --> done["Обновить экраны,<br/>уведомление с кнопкой «Отменить»"]
    done --> undo{"Нажата «Отменить»?"}
    undo -- да --> restore["Восстановить снимок базы"] --> finish
    undo -- нет --> export["По желанию: сохранить<br/>список замен в файл"] --> finish
```

## 5. Диаграмма прецедентов (карта прецедентов)

```mermaid
flowchart LR
    admin(["👤 Завуч"])
    excel(["🗎 Excel / CSV"])

    subgraph sys["Timetra"]
        uc_refs(["Вести справочники:<br/>учителя, классы, предметы,<br/>кабинеты, звонки"])
        uc_sanpin(["Заполнить баллы сложности СанПиН"])
        uc_load(["Задать нагрузку"])
        uc_auto(["Составить расписание автоматически"])
        uc_grid(["Править сетку перетаскиванием"])
        uc_check(["Проверить накладки"])
        uc_versions(["Вести варианты расписания"])
        uc_subst(["Оформить замену на дату"])
        uc_move(["Перенести урок в пределах дня"])
        uc_extra(["Добавить дополнительный урок"])
        uc_import(["Импортировать данные"])
        uc_export(["Экспортировать данные и сетку"])
        uc_template(["Сохранить шаблон для заполнения"])
        uc_undo(["Отменить действие"])
        uc_settings(["Настроить тему, текст,<br/>подсказки, чётность недель"])
    end

    admin --> uc_refs
    admin --> uc_load
    admin --> uc_auto
    admin --> uc_grid
    admin --> uc_check
    admin --> uc_versions
    admin --> uc_subst
    admin --> uc_extra
    admin --> uc_import
    admin --> uc_export
    admin --> uc_undo
    admin --> uc_settings

    uc_refs -. "include" .-> uc_sanpin
    uc_auto -. "include" .-> uc_check
    uc_grid -. "include" .-> uc_check
    uc_move -. "extend" .-> uc_subst
    uc_template -. "extend" .-> uc_import

    uc_import --- excel
    uc_export --- excel
    uc_template --- excel
```
