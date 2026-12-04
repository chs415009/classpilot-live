"""Where the post-class report reads its rows from.

SnowflakeReportSource   the pipeline's REPORT views (read-only SELECT, CLASSPILOT_AGENT_ROLE)
LocalReportSource       the same rows computed from the service's own trace and decision
                        log, so the report works offline (mock backend, tests, front-end
                        development). It follows pipeline/dbt/models/report.

Both return `ReportRows`; the views' v1 columns are the interface (pipeline schema.yml).
"""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from classpilot.contracts.report import PollOptionRow, QuestionRow, ReportRows, SessionRow
from classpilot.service.exports import session_lines

IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")


class ReportSourceError(Exception):
    """The rows could not be read (connection, permission, or missing view)."""


class ReportSource(Protocol):
    def rows(self, session_id: str) -> ReportRows: ...


def iso(value) -> str | None:
    """A timestamp from Snowflake (TIMESTAMP_NTZ, UTC) or a string, as ISO-8601 UTC."""
    if value is None:
        return None
    if isinstance(value, datetime):
        value = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        return value.isoformat().replace("+00:00", "Z")
    return str(value)


def _citations(value) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):  # the connector returns ARRAY columns as JSON text
        value = json.loads(value)
    return [str(v) for v in value]


# ---------- Snowflake ----------

SESSION_SQL = (
    "SELECT SESSION_ID, LESSON_ID, EXPORTED_AT, QUESTION_COUNT, ANSWERED_COUNT, "
    "ESCALATED_COUNT, POLL_COUNT, EXPLAIN_COUNT, REVEAL_COUNT "
    "FROM {schema}.{view} WHERE SESSION_ID = %s ORDER BY LESSON_ID"
)
QUESTIONS_SQL = (
    "SELECT SESSION_ID, DECISION_ID, LESSON_ID, SEGMENT_ID, ANONYMOUS_LEARNER_ID, "
    "QUESTION_TEXT, SUBMITTED_AT, FINAL_ACTION, ANSWER_TEXT, CITATIONS, ESCALATION_REASON "
    "FROM {schema}.{view} WHERE SESSION_ID = %s ORDER BY SUBMITTED_AT, DECISION_ID"
)
POLLS_SQL = (
    "SELECT SESSION_ID, DECISION_ID, LESSON_ID, SEGMENT_ID, POLL_ID, OPTION, RESPONSE_COUNT, "
    "IS_CORRECT, CONNECTED_STUDENTS, ANSWERS_RECEIVED, FINAL_ACTION, MISCONCEPTION_ID, "
    "REMEDIATION_ID, REMEDIATION_TEXT "
    "FROM {schema}.{view} WHERE SESSION_ID = %s ORDER BY DECISION_ID, OPTION"
)
SESSION_KEYS = (
    "session_id",
    "lesson_id",
    "exported_at",
    "question_count",
    "answered_count",
    "escalated_count",
    "poll_count",
    "explain_count",
    "reveal_count",
)
QUESTION_KEYS = (
    "session_id",
    "decision_id",
    "lesson_id",
    "segment_id",
    "anonymous_learner_id",
    "question_text",
    "submitted_at",
    "final_action",
    "answer_text",
    "citations",
    "escalation_reason",
)
POLL_KEYS = (
    "session_id",
    "decision_id",
    "lesson_id",
    "segment_id",
    "poll_id",
    "option",
    "response_count",
    "is_correct",
    "connected_students",
    "answers_received",
    "final_action",
    "misconception_id",
    "remediation_id",
    "remediation_text",
)


class SnowflakeReportSource:
    """Read the REPORT views in the connection's database. Only SELECTs."""

    def __init__(self, connection, schema: str, views: dict[str, str]):
        names = [schema, *views.values()]
        if not all(IDENTIFIER.match(n) for n in names):
            raise ValueError(f"report object names must be plain identifiers: {names}")
        self.connection, self.schema, self.views = connection, schema, views

    def _select(self, template: str, view: str, keys: tuple, session_id: str) -> list[dict]:
        sql = template.format(schema=self.schema, view=self.views[view])
        cursor = self.connection.cursor()
        try:
            rows = cursor.execute(sql, (session_id,)).fetchall()
        except Exception as exc:
            raise ReportSourceError(f"{self.views[view]}: {str(exc)[:200]}") from exc
        finally:
            cursor.close()
        return [dict(zip(keys, row, strict=True)) for row in rows]

    def rows(self, session_id: str) -> ReportRows:
        sessions = self._select(SESSION_SQL, "session_summary", SESSION_KEYS, session_id)
        questions = self._select(QUESTIONS_SQL, "questions", QUESTION_KEYS, session_id)
        polls = self._select(POLLS_SQL, "poll_results", POLL_KEYS, session_id)
        for row in sessions:
            row["exported_at"] = iso(row["exported_at"])
        for row in questions:
            row["submitted_at"] = iso(row["submitted_at"])
            row["citations"] = _citations(row["citations"])
        return ReportRows(
            sessions=[SessionRow.model_validate(r) for r in sessions],
            questions=[QuestionRow.model_validate(r) for r in questions],
            poll_options=[PollOptionRow.model_validate(r) for r in polls],
        )


# ---------- local (mock backend) ----------


def _jsonl(path: Path, session_id: str) -> list[dict]:
    return [json.loads(line) for line in session_lines(path, session_id)]


class LocalReportSource:
    """The REPORT view rows from the service's trace and decision log files."""

    def __init__(self, trace_path: Path, log_path: Path):
        self.trace_path, self.log_path = trace_path, log_path

    def rows(self, session_id: str) -> ReportRows:
        traces = _jsonl(self.trace_path, session_id)
        runs = [r for r in traces if r.get("record_type") == "run"]
        evidence = [r for r in traces if r.get("record_type") == "poll_evidence"]
        log = {e["decision"]["decision_id"]: e for e in _jsonl(self.log_path, session_id)}

        sessions: dict[str, dict] = {}
        for run in runs:
            s = sessions.setdefault(
                run["lesson_id"], {"session_id": session_id, "lesson_id": run["lesson_id"]}
            )
            key = {
                "answer": "answered_count",
                "escalate": "escalated_count",
                "explain": "explain_count",
                "reveal": "reveal_count",
            }[run["final_action"]]
            count = "question_count" if run["path"] == "question" else "poll_count"
            s[count] = s.get(count, 0) + 1
            s[key] = s.get(key, 0) + 1

        questions = []
        for run in runs:
            if run["path"] != "question":
                continue
            entry = log.get(run["run_id"], {})
            question, decision = entry.get("question") or {}, entry.get("decision") or {}
            questions.append(
                QuestionRow(
                    session_id=session_id,
                    decision_id=run["run_id"],
                    lesson_id=run["lesson_id"],
                    segment_id=run["segment_id"],
                    anonymous_learner_id=question.get("anonymous_learner_id"),
                    question_text=question.get("question_text"),
                    submitted_at=question.get("submitted_at"),
                    final_action=run["final_action"],
                    answer_text=decision.get("answer_text"),
                    citations=decision.get("citations"),
                    escalation_reason=run["escalation_reason"],
                )
            )
        questions.sort(key=lambda q: (q.submitted_at or "", q.decision_id))

        run_by_id = {r["run_id"]: r for r in runs}
        poll_options = []
        for ev in evidence:
            run = run_by_id.get(ev["run_id"])
            if run is None:
                continue  # the pipeline's view joins on the run record as well
            entry = log.get(ev["run_id"], {})
            poll_options.append(
                PollOptionRow(
                    session_id=session_id,
                    decision_id=ev["run_id"],
                    lesson_id=run["lesson_id"],
                    segment_id=run["segment_id"],
                    poll_id=ev["poll_id"],
                    option=ev["option"],
                    response_count=ev["response_count"],
                    is_correct=ev["is_correct"],
                    connected_students=ev.get("connected_students"),
                    answers_received=(entry.get("poll_evidence") or {}).get("answers_received"),
                    final_action=run["final_action"],
                    misconception_id=run["misconception_id"],
                    remediation_id=run["remediation_id"],
                    remediation_text=(entry.get("decision") or {}).get("remediation_text"),
                )
            )
        poll_options.sort(key=lambda p: (p.decision_id, p.option))
        return ReportRows(
            sessions=[SessionRow.model_validate(s) for _, s in sorted(sessions.items())],
            questions=questions,
            poll_options=poll_options,
        )
