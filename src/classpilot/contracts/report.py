"""Post-class report: the JSON of `GET /sessions/{session_id}/report` and the rows it is
built from (the pipeline's REPORT views).

Every number and list comes from code (the REPORT views, the lesson manifests). Only
`summary` is written by an LLM: prose that describes those numbers and lists, each item
tied to the poll or decision ids it is about (BEHAVIOR 7). Student names, attendance,
and session times are not here: the front end adds them from its own data, keyed by
`anonymous_learner_id` (docs/agent/handoff/FRONTEND_HANDOFF.md).
"""

from typing import Literal

from pydantic import BaseModel

from classpilot.contracts.live import Action, EscalationReason

REPORT_SCHEMA_VERSION = "report-v1"
SummaryStatus = Literal["ok", "failed", "skipped"]


# ---------- rows of the REPORT views (pipeline/dbt/models/report, v1 columns) ----------


class SessionRow(BaseModel):
    """V_SESSION_SUMMARY: one row per session and lesson."""

    session_id: str
    lesson_id: str
    exported_at: str | None = None
    question_count: int = 0
    answered_count: int = 0
    escalated_count: int = 0
    poll_count: int = 0
    explain_count: int = 0
    reveal_count: int = 0


class QuestionRow(BaseModel):
    """V_QUESTIONS: one row per question decision."""

    session_id: str
    decision_id: str
    lesson_id: str
    segment_id: str | None = None
    anonymous_learner_id: str | None = None
    question_text: str | None = None
    submitted_at: str | None = None
    final_action: Action
    answer_text: str | None = None
    citations: list[str] | None = None
    escalation_reason: EscalationReason | None = None


class PollOptionRow(BaseModel):
    """V_POLL_RESULTS: one row per option of each poll decision."""

    session_id: str
    decision_id: str
    lesson_id: str
    segment_id: str | None = None
    poll_id: str
    option: str
    response_count: int
    is_correct: bool
    connected_students: int | None = None
    answers_received: int | None = None
    final_action: Action
    misconception_id: str | None = None
    remediation_id: str | None = None
    remediation_text: str | None = None


class ReportRows(BaseModel):
    sessions: list[SessionRow]
    questions: list[QuestionRow]
    poll_options: list[PollOptionRow]


# ---------- the report ----------


class ReportLesson(BaseModel):
    lesson_id: str
    title: str | None


class ReportTotals(BaseModel):
    question_count: int
    answered_count: int
    escalated_count: int
    poll_count: int
    explain_count: int
    avg_correct_pct: float | None  # mean of the polls' correct_pct; null without answers


class ReportPoll(BaseModel):
    poll_id: str
    lesson_id: str
    segment_id: str | None
    decision_id: str
    question: str
    options: dict[str, str]
    correct_option: str
    option_counts: dict[str, int]
    answers_received: int
    connected_students: int | None
    correct_pct: float | None  # correct answers / answers_received; null without answers
    action: Action  # explain | reveal
    explained_option: str | None  # explain only
    misconception: str | None  # explain only
    remediation_text: str | None  # explain only


class ReportQuestion(BaseModel):
    decision_id: str
    lesson_id: str
    segment_id: str | None
    anonymous_learner_id: str | None
    question_text: str | None
    submitted_at: str | None
    action: Action  # answer | escalate
    answer_text: str | None
    citations: list[str] | None
    escalation_reason: EscalationReason | None


class MisconceptionNote(BaseModel):
    text: str
    poll_ids: list[str]


class FollowUpNote(BaseModel):
    text: str
    decision_ids: list[str]


class ReportSummary(BaseModel):
    """LLM-written prose about the data above. On `failed` or `skipped` the text fields
    are null or empty; the rest of the report is complete either way."""

    status: SummaryStatus
    overview: str | None = None
    misconceptions: list[MisconceptionNote] = []
    follow_up: list[FollowUpNote] = []
    model: str | None = None


class Report(BaseModel):
    schema_version: str = REPORT_SCHEMA_VERSION
    session_id: str
    generated_at: str
    exported_at: str | None
    lessons: list[ReportLesson]
    totals: ReportTotals
    polls: list[ReportPoll]
    questions: list[ReportQuestion]
    summary: ReportSummary
