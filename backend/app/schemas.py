from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime
from uuid import UUID

# --- Auth Schemas ---
class UserRegister(BaseModel):
    name: str
    email: str
    password: str

class UserLogin(BaseModel):
    email: str
    password: str

class TokenResponse(BaseModel):
    access_token: str
    token_type: str
    user: dict

# --- Schedule & Conflict Schemas ---
class ScheduleCreate(BaseModel):
    title: str
    type: str = Field(default="event", pattern="^(class|exam|event|study)$")
    priority: str = Field(default="medium", pattern="^(low|medium|high)$")
    start_time: datetime
    end_time: datetime
    force: bool = False

class ScheduleUpdate(BaseModel):
    start_time: datetime
    end_time: datetime
    force: bool = False

class ScheduleResponse(BaseModel):
    id: UUID
    title: str
    type: str
    priority: str = "medium"
    start_time: datetime
    end_time: datetime

    class Config:
        from_attributes = True

class ResolutionSlot(BaseModel):
    start_time: datetime
    end_time: datetime
    label: str

class ConflictAlert(BaseModel):
    message: str
    conflicting_events: List[ScheduleResponse]
    suggested_resolutions: List[ResolutionSlot]

# --- Task Schemas ---
class TaskCreate(BaseModel):
    title: str
    description: Optional[str] = None
    priority: str = Field(default="medium", pattern="^(low|medium|high)$")
    estimated_hours: float = 2.0
    deadline: datetime

class TaskResponse(BaseModel):
    id: UUID
    title: str
    description: Optional[str]
    priority: str
    estimated_hours: float
    deadline: datetime

    class Config:
        from_attributes = True

# --- Natural Language Input Schemas ---
class NLPRequest(BaseModel):
    prompt: str

class NLPParsedOutput(BaseModel):
    """Legacy single-event parse result (kept for backward compatibility)."""
    intent_type: str = Field(description="Either 'schedule' for a specific time block or 'task' for a deadline item")
    title: str = Field(description="Concise title of the class, exam, study block, or task")
    event_type: str = Field(default="study", description="One of: class, exam, event, study")
    priority: str = Field(default="medium", description="One of: low, medium, high")
    start_time: str = Field(description="ISO 8601 start datetime YYYY-MM-DDTHH:MM:SS")
    end_time: str = Field(description="ISO 8601 end datetime YYYY-MM-DDTHH:MM:SS")
    estimated_hours: float = Field(default=1.0, description="Duration in hours")

class NLPAction(BaseModel):
    """One typed action the user asked for in plain English.

    The LLM only *translates* intent into this whitelist; the backend
    validates every reference against the user's real data and the UI
    previews every action before anything executes.
    """
    action_type: str = Field(
        description=(
            "One of: create_schedule, create_task, delete_schedule, "
            "reschedule_schedule, generate_study_plan, balance_workload, "
            "add_semester_event, distribute_semester"
        )
    )
    title: str = Field(default="", description="Concise title for creates; matched title for targeted actions")
    event_type: str = Field(default="study", description="One of: class, exam, event, study")
    priority: str = Field(default="medium", description="One of: low, medium, high")
    start_time: str = Field(default="", description="ISO 8601 start (creates/reschedules); end_time for tasks")
    end_time: str = Field(default="", description="ISO 8601 end (creates/reschedules)")
    estimated_hours: float = Field(default=1.0, description="Duration in hours (create_task)")
    target_schedule_id: str = Field(default="", description="Exact schedule UUID from the grounding context (delete/reschedule)")
    target_schedule_title: str = Field(default="", description="Title of the schedule to delete/reschedule, as shown in the context")
    target_task_id: str = Field(default="", description="Exact task UUID from the grounding context (generate_study_plan)")
    target_task_title: str = Field(default="", description="Title of the task to generate a study plan for")
    semester_event_type: str = Field(default="exam", description="exam, midterm, project, or deadline (add_semester_event)")

class NLPActionsOutput(BaseModel):
    actions: List[NLPAction]
    summary: str = Field(default="", description="One-sentence human-readable summary of what the user asked for")

class WorkloadBalanceRequest(BaseModel):
    dry_run: bool = False

# --- Smart Study Session Generator Schemas ---
class SubtopicItem(BaseModel):
    topic: str = Field(description="Specific subtopic or chapter to study")
    duration_minutes: int = Field(description="Recommended study session length in minutes, between 30 and 120")

class LLMStudyBreakdown(BaseModel):
    subtopics: List[SubtopicItem]

class StudyPlanGenerateRequest(BaseModel):
    task_id: UUID

class StudySessionResponse(BaseModel):
    id: UUID
    plan_id: UUID
    topic: str
    duration_minutes: int
    scheduled_start: datetime
    completed: bool

    class Config:
        from_attributes = True

class StudyPlanResponse(BaseModel):
    id: UUID
    task_id: UUID
    task_title: str
    generated_at: datetime
    status: str
    sessions: List[StudySessionResponse]

# --- Workload Balancing Schemas ---
class DailyLoadItem(BaseModel):
    date: str
    total_hours: float
    event_count: int
    overloaded: bool

class WorkloadBalanceResponse(BaseModel):
    moved_events_count: int
    details: List[str]
    daily_summary: List[DailyLoadItem]

# --- Semester Planner Schemas ---
class SemesterPlanCreate(BaseModel):
    semester_start: datetime
    semester_end: datetime

class SemesterEventCreate(BaseModel):
    semester_plan_id: UUID
    title: str
    type: str = Field(default="exam", description="exam, midterm, project, or deadline")
    date: datetime

class SemesterEventResponse(BaseModel):
    id: UUID
    semester_plan_id: UUID
    title: str
    type: str
    date: datetime
    risk_level: str

    class Config:
        from_attributes = True

class SemesterPlanResponse(BaseModel):
    id: UUID
    semester_start: datetime
    semester_end: datetime
    created_at: datetime
    events: List[SemesterEventResponse]
    high_risk_weeks: List[str]