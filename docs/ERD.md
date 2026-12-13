# Entity-Relationship Diagram

Source of truth: `backend/app/models.py` (SQLAlchemy). All primary keys are
UUIDs; all foreign keys cascade on delete.

```mermaid
erDiagram
    users ||--o{ tasks : owns
    users ||--o{ schedules : owns
    users ||--o{ semester_plans : owns
    users ||--o{ conflicts : owns
    tasks ||--o{ study_plans : generates
    study_plans ||--o{ study_sessions : contains
    semester_plans ||--o{ semester_events : contains

    users {
        UUID id PK
        string name
        string email UK
        string password_hash
        json preferences
    }
    tasks {
        UUID id PK
        UUID user_id FK
        string title
        string description
        string priority "low|medium|high"
        float estimated_hours
        datetime deadline
    }
    schedules {
        UUID id PK
        UUID user_id FK
        string title
        string type "class|exam|event|study"
        string priority "low|medium|high"
        datetime start_time
        datetime end_time
    }
    study_plans {
        UUID id PK
        UUID task_id FK
        datetime generated_at
        string status
    }
    study_sessions {
        UUID id PK
        UUID plan_id FK
        string topic
        int duration_minutes
        datetime scheduled_start
        bool completed
    }
    semester_plans {
        UUID id PK
        UUID user_id FK
        datetime semester_start
        datetime semester_end
        datetime created_at
    }
    semester_events {
        UUID id PK
        UUID semester_plan_id FK
        string title
        string type "exam|midterm|project|deadline"
        datetime date
        string risk_level "low|medium|high"
    }
    conflicts {
        UUID id PK
        UUID user_id FK
        UUID session_a_id
        UUID session_b_id
        bool resolved
    }
```

## Notes

- `schedules.priority` (added for the workload balancer) drives the
  relocation order: on overloaded days the lowest-priority flexible
  (`study`/`event`) blocks move first; `class`/`exam` blocks never move.
- `conflicts.session_a_id` references the existing schedule;
  `session_b_id` references either the proposed schedule (which was
  rejected with a 409) or the schedule being moved.
- `study_sessions` mirror their calendar blocks in `schedules`
  (`type=study`, titled `Study: <topic>`), so toggling completion in the
  Study Planner tab and viewing the Calendar tab stay consistent.
- `users.preferences` stores per-user study-day bounds
  (`study_day_start`/`study_day_end`); currently informational — the
  scheduler uses fixed 09:00–21:00 windows (see Limitations in
  `ARCHITECTURE.md` / thesis).
