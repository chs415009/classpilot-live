"""The report's LLM summary: prose about numbers and lists that code already computed.

The LLM gets the built report's data and writes an overview, notes on the
misconceptions behind explained polls, and follow-up notes on escalated questions. It
decides nothing: code chooses which polls and questions it may write about, drops any
note whose ids are not among them, and caps the lengths. Any LLM error, timeout, or
unusable reply gives `status: failed` and an empty summary; the report itself is
complete either way (agent rules: an LLM failure leads to a safe outcome).
"""

from classpilot.adapters.llm import LLMClient, LLMError, call_llm
from classpilot.contracts.report import FollowUpNote, MisconceptionNote, Report, ReportSummary

TASK = "report_summary"
MAX_NOTES = 5
MAX_OVERVIEW_CHARS = 1200
MAX_NOTE_CHARS = 400


def summary_inputs(report: Report) -> dict:
    """What the writer sees: totals, every poll, and the escalated questions."""
    t = report.totals
    return {
        "lessons": [lesson.title or lesson.lesson_id for lesson in report.lessons],
        "totals": t.model_dump(),
        "polls": [
            {
                "poll_id": p.poll_id,
                "question": p.question,
                "correct_option": p.correct_option,
                "option_counts": p.option_counts,
                "answers_received": p.answers_received,
                "correct_pct": p.correct_pct,
                "action": p.action,
                "explained_option": p.explained_option,
                "misconception": p.misconception,
            }
            for p in report.polls
        ],
        "escalated": [
            {
                "decision_id": q.decision_id,
                "question_text": q.question_text,
                "escalation_reason": q.escalation_reason,
            }
            for q in report.questions
            if q.action == "escalate"
        ],
    }


def _text(value, limit: int) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    value = " ".join(value.split())
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def _notes(items, id_field: str, allowed: set[str]) -> list[tuple[str, list[str]]]:
    """Notes whose ids are all known (unknown ids are removed; no id left: dropped)."""
    out = []
    for item in items if isinstance(items, list) else []:
        if hasattr(item, "model_dump"):
            item = item.model_dump()
        if not isinstance(item, dict):
            continue
        text = _text(item.get("text"), MAX_NOTE_CHARS)
        ids = item.get(id_field) if isinstance(item.get(id_field), list) else []
        ids = [i for i in ids if isinstance(i, str) and i in allowed]
        if text and ids:
            out.append((text, list(dict.fromkeys(ids))))
    return out[:MAX_NOTES]


def check_summary(raw: dict, inputs: dict, model: str | None) -> ReportSummary:
    overview = _text(raw.get("overview"), MAX_OVERVIEW_CHARS)
    if overview is None:
        return ReportSummary(status="failed", model=model)
    explained = {p["poll_id"] for p in inputs["polls"] if p["action"] == "explain"}
    escalated = {q["decision_id"] for q in inputs["escalated"]}
    return ReportSummary(
        status="ok",
        overview=overview,
        misconceptions=[
            MisconceptionNote(text=text, poll_ids=ids)
            for text, ids in _notes(raw.get("misconceptions"), "poll_ids", explained)
        ],
        follow_up=[
            FollowUpNote(text=text, decision_ids=ids)
            for text, ids in _notes(raw.get("follow_up"), "decision_ids", escalated)
        ],
        model=model,
    )


def write_summary(
    report: Report, writer: LLMClient, timeout_s: float, model: str | None
) -> ReportSummary:
    """One LLM call; `skipped` (no call) when the session has no polls and no questions."""
    if not report.polls and not report.questions:
        return ReportSummary(status="skipped")
    inputs = summary_inputs(report)
    try:
        raw = call_llm(writer, TASK, inputs, timeout_s)
    except LLMError:
        return ReportSummary(status="failed", model=model)
    return check_summary(raw, inputs, model)


class MockReportWriter:
    """Deterministic template summary for the mock backend and tests."""

    def complete(self, task: str, inputs: dict) -> dict:
        if task != TASK:
            raise KeyError(task)
        t = inputs["totals"]
        avg = t["avg_correct_pct"]
        parts = [f"{t['poll_count']} poll(s) ran"]
        if avg is not None:
            parts.append(f"students averaged {round(avg * 100)}% correct")
        parts.append(
            f"{t['question_count']} question(s) were asked, {t['answered_count']} answered "
            f"and {t['escalated_count']} saved for the professor"
        )
        return {
            "overview": "; ".join(parts) + ".",
            "misconceptions": [
                {"text": f"Many students chose: {p['misconception']}", "poll_ids": [p["poll_id"]]}
                for p in inputs["polls"]
                if p["action"] == "explain" and p["misconception"]
            ],
            "follow_up": [
                {"text": f"Follow up: {q['question_text']}", "decision_ids": [q["decision_id"]]}
                for q in inputs["escalated"]
            ],
        }
