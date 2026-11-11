# Timetra — Diagrams

Русская версия: [diagrams.ru.md](diagrams.ru.md)

## 1. System Architecture

A Windows desktop application: a single process, a tkinter UI, data in a local SQLite database. No server, no network.

```mermaid
flowchart TB
    user(["Deputy head / timetable author"])

    subgraph ui["UI — timetra/ui (tkinter)"]
        app["App<br/>main window, side menu,<br/>toasts, undo"]
        screens["Screens:<br/>Schedule · Substitutions · Check · Workload<br/>References · Import & Export · Settings · Getting Started"]
        widgets["ScheduleGrid, dialogs, widgets,<br/>theme"]
    end

    subgraph services["Logic — timetra/services"]
        autoplace["autoplace<br/>automatic scheduling by difficulty scores"]
        checks["checks<br/>conflicts and warnings"]
        subst["substitutions<br/>substitutions, moves, extra lessons by date"]
        sanpin["sanpin<br/>SanPiN difficulty scores"]
    end

    subgraph io["File exchange — timetra/io"]
        exchange["exchange<br/>references and workload as workbook sheets"]
        grid["grid<br/>whole-school schedule as a grid"]
        tables["tables<br/>read / write .xlsx / .xls / .csv"]
    end

    subgraph data["Data — timetra/db"]
        repo["Repo<br/>all SQL queries, database snapshots"]
        conn["connection<br/>schema creation and upgrades"]
        db[("SQLite timetra.db<br/>tables, views,<br/>classroom occupancy triggers")]
    end

    files[/"Excel and CSV files"/]
    settings[/"settings.json"/]

    user --> app
    app --> screens --> widgets
    app -- "mutate: snapshot + transaction" --> repo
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

Key decisions:

- Every data change goes through `App.mutate`: a snapshot of the whole database (`Repo.snapshot`) is taken before the transaction, so undo just restores a snapshot, up to 30 steps.
- A classroom cannot host two lessons at the same time: this is enforced by database triggers, not only by the UI.
- The database and settings live in `%LOCALAPPDATA%\Timetra`, because a regular user cannot write to the program folder.

## 2. ER Diagram

```mermaid
erDiagram
  grades ||--o{ grade_load_limits : "limit"
  grades ||--o{ classes : "grade"
  grades ||--o{ subject_difficulty : "grade"
  subjects ||--o{ subject_difficulty : "score"
  subjects ||--o{ teacher_subjects : "subject"
  teachers ||--o{ teacher_subjects : "can teach"
  teachers |o--o{ classes : "class teacher"
  shifts ||--o{ classes : "shift"
  shifts ||--o{ lesson_slots : "bell times"
  classrooms |o--o{ classes : "home room"
  room_types |o--o{ subjects : "requires room"
  room_types ||--o{ classrooms : "type"
  teachers ||--o{ teacher_unavailability : "unavailable"
  weekdays ||--o{ teacher_unavailability : "day"
  lesson_slots ||--o{ teacher_unavailability : "slot"
  classes ||--o{ workload : "class"
  subjects ||--o{ workload : "subject"
  teachers ||--o{ workload : "teaches"
  workload ||--o{ schedule : "placed as"
  schedule_versions ||--o{ schedule : "version"
  week_types ||--o{ schedule : "week"
  weekdays ||--o{ schedule : "day"
  lesson_slots ||--o{ schedule : "slot"
  classrooms |o--o{ schedule : "room"
  schedule ||--o{ substitutions : "change on date"
  teachers |o--o{ substitutions : "substitute"
  subjects |o--o{ substitutions : "other subject"
  classrooms |o--o{ substitutions : "other room"
  lesson_slots |o--o{ substitutions : "moved to"
  schedule_versions ||--o{ extra_lessons : "version"
  week_types ||--o{ extra_lessons : "week"
  lesson_slots ||--o{ extra_lessons : "slot"
  classes ||--o{ extra_lessons : "class"
  subjects ||--o{ extra_lessons : "subject"
  teachers ||--o{ extra_lessons : "teaches"
  classrooms |o--o{ extra_lessons : "room"

  grades {
    int number PK
    int max_daily_lessons "nullable"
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
    int study_days "5 or 6"
    int students_count "nullable"
    int class_teacher_id FK "nullable"
    int home_classroom_id FK "nullable"
  }
  subjects {
    int id PK
    text name UK
    text short_name "nullable"
    int required_room_type_id FK "nullable"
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
    text patronymic "nullable"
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
    text starts_at "HH:MM, nullable"
    text ends_at "HH:MM, nullable"
  }
  room_types {
    int id PK
    text name UK
  }
  classrooms {
    int id PK
    text number UK
    int capacity "nullable"
    int room_type_id FK
  }
  week_types {
    int id PK
    text name UK "odd, even"
  }
  weekdays {
    int id PK "ISO: 1 = Monday"
    text name UK
  }
  workload {
    int id PK
    int class_id FK,UK
    int subject_id FK,UK
    int subgroup UK "0 = whole class"
    int teacher_id FK
    int lessons_per_fortnight
  }
  schedule_versions {
    int id PK
    text name UK
    text created_at
    int is_active "at most one active"
  }
  schedule {
    int id PK
    int version_id FK,UK
    int workload_id FK,UK
    int week_type_id FK,UK
    int weekday_id FK,UK
    int lesson_slot_id FK,UK
    int classroom_id FK "nullable"
  }
  substitutions {
    int id PK
    int schedule_id FK,UK
    text lesson_date UK "YYYY-MM-DD"
    int teacher_id FK "null = unchanged"
    int subject_id FK "null = unchanged"
    int classroom_id FK "null = unchanged"
    int lesson_slot_id FK "null = not moved"
    int is_cancelled
    text note
  }
  extra_lessons {
    int id PK
    int version_id FK
    text lesson_date "YYYY-MM-DD"
    int week_type_id FK
    int lesson_slot_id FK
    int class_id FK
    int subgroup "0 = whole class"
    int subject_id FK
    int teacher_id FK
    int classroom_id FK "nullable"
    text note
  }
```

Besides tables, the schema contains the views `schedule_view`, `simultaneous_lessons`, `schedule_conflicts`, `daily_difficulty` and classroom occupancy triggers for `schedule`, `substitutions` and `extra_lessons`.

## 3. Class Diagram (Domain Model)

```mermaid
classDiagram
    direction LR

    class Teacher {
        last name
        first name
        patronymic
        subjects: Subject[*]
        unavailability: day and slot[*]
    }
    class SchoolClass {
        grade: 1..11
        letter
        study days: 5 or 6
        students
    }
    class Subject {
        name
        short name
        difficulty scores per grade
    }
    class Classroom {
        number
        capacity
    }
    class RoomType {
        name
    }
    class Shift {
        name
    }
    class LessonSlot {
        number
        starts at
        ends at
        overlaps(other) bool
    }
    class Workload {
        subgroup: 0 = whole class
        lessons per fortnight
    }
    class ScheduleVersion {
        name
        active
        copy(name) ScheduleVersion
    }
    class Lesson {
        week: odd or even
        weekday
    }
    class Substitution {
        date
        cancelled
        note
    }
    class ExtraLesson {
        date
        subgroup
        note
    }

    SchoolClass "*" --> "1" Shift
    SchoolClass "*" --> "0..1" Teacher : class teacher
    SchoolClass "*" --> "0..1" Classroom : home room
    Classroom "*" --> "1" RoomType
    Subject "*" --> "0..1" RoomType : requires room
    LessonSlot "*" --> "1" Shift

    Workload "*" --> "1" SchoolClass
    Workload "*" --> "1" Subject
    Workload "*" --> "1" Teacher

    ScheduleVersion "1" *-- "*" Lesson
    Lesson "*" --> "1" Workload
    Lesson "*" --> "1" LessonSlot
    Lesson "*" --> "0..1" Classroom

    Lesson "1" *-- "*" Substitution : by date
    Substitution ..> Teacher : other teacher
    Substitution ..> Subject : other subject
    Substitution ..> Classroom : other room
    Substitution ..> LessonSlot : moved to

    ScheduleVersion "1" *-- "*" ExtraLesson
    ExtraLesson "*" --> "1" SchoolClass
    ExtraLesson "*" --> "1" Subject
    ExtraLesson "*" --> "1" Teacher
    ExtraLesson "*" --> "1" LessonSlot
    ExtraLesson "*" --> "0..1" Classroom
```

`Lesson` is a row of the `schedule` table, `SchoolClass` is the `classes` table. A substitution stores only the differences from the schedule: empty fields are taken from the lesson.

## 4. Activity Diagram (Substitution Lifecycle)

A request in Timetra is a change to a lesson on a specific date: another teacher, subject or room, a move, or a cancellation.

```mermaid
flowchart TD
    start(("Start")) --> open["Open the Substitutions screen"]
    open --> date["Pick a date"]
    date --> sunday{"Sunday?"}
    sunday -- yes --> empty["No lessons"] --> finish(("End"))
    sunday -- no --> load["Show the day's lessons:<br/>week parity from the date,<br/>schedule + substitutions + extra lessons"]
    load --> pick["Pick a lesson"]
    pick --> dialog["Substitution dialog:<br/>free teachers listed first"]
    dialog --> edit["Change teacher, subject,<br/>room, lesson slot<br/>or tick 'No lesson'"]
    edit --> cancelled{"Lesson cancelled?"}
    cancelled -- yes --> diff
    cancelled -- no --> check["Check for the date:<br/>room, teacher, class,<br/>unavailability, teacher's subjects"]
    check --> busy{"Room busy?"}
    busy -- yes --> blocked["Saving blocked,<br/>show the reason"] --> edit
    busy -- no --> warn["Show warnings<br/>or 'No conflicts'"]
    warn --> decide{"Save?"}
    decide -- "no, fix" --> edit
    decide -- "cancel" --> finish
    decide -- yes --> diff["Keep only the differences<br/>from the schedule"]
    diff --> nochange{"No differences?"}
    nochange -- "yes, no substitution existed" --> finish
    nochange -- "yes, substitution existed" --> remove["Delete the substitution"]
    nochange -- no --> save["Save the substitution"]
    save --> tx["App.mutate: DB snapshot,<br/>transaction, DB triggers"]
    remove --> tx
    tx --> ok{"Integrity error?"}
    ok -- yes --> err["Plain-language error message"] --> edit
    ok -- no --> done["Refresh screens,<br/>toast with an Undo button"]
    done --> undo{"Undo pressed?"}
    undo -- yes --> restore["Restore the DB snapshot"] --> finish
    undo -- no --> export["Optionally save<br/>the substitution list to a file"] --> finish
```

## 5. Use Case Diagram (Use Case Map)

```mermaid
flowchart LR
    admin(["👤 Deputy head"])
    excel(["🗎 Excel / CSV"])

    subgraph sys["Timetra"]
        uc_refs(["Maintain references:<br/>teachers, classes, subjects,<br/>rooms, bell times"])
        uc_sanpin(["Fill SanPiN difficulty scores"])
        uc_load(["Define workload"])
        uc_auto(["Build the schedule automatically"])
        uc_grid(["Edit the grid by drag and drop"])
        uc_check(["Check for conflicts"])
        uc_versions(["Manage schedule versions"])
        uc_subst(["Register a substitution for a date"])
        uc_move(["Move a lesson within the day"])
        uc_extra(["Add an extra lesson"])
        uc_import(["Import data"])
        uc_export(["Export data and the grid"])
        uc_template(["Save a fill-in template"])
        uc_undo(["Undo an action"])
        uc_settings(["Configure theme, text size,<br/>tips, week parity"])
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
