"""Build the post-class report from the REPORT view rows and the lesson manifests.

Plain code, no LLM: every number, list, and text field here comes from the rows or a
manifest. The LLM summary is added afterwards (`report/summary.py`).
"""

from dataclasses import dataclass

from classpilot.contracts.manifest import Manifest
from classpilot.contracts.report import (
    PollOptionRow,
    Report,
    ReportLesson,
    ReportPoll,
    ReportQuestion,
    ReportRows,
    ReportSummary,
    ReportTotals,
)


class SessionNotFound(Exception):
    """The REPORT views have no rows for this session (not ingested yet)."""


class ManifestMissing(Exception):
    """A lesson of the session has no manifest in this service."""

    def __init__(self, lesson_ids: list[str]):
        super().__init__(", ".join(lesson_ids))
        self.lesson_ids = lesson_ids


@dataclass
class LessonInfo:
    title: str | None
    manifest: Manifest


def pct(part: int, whole: int | None) -> float | None:
    return round(part / whole, 4) if whole else None


def poll_order(manifest: Manifest) -> dict[str, int]:
    """Manifest position of each question id (segment order, then question order)."""
    order: dict[str, int] = {}
    for segment in manifest.segments:
        for question_id in segment.questions:
            order.setdefault(question_id, len(order))
    return order


def build_poll(options: list[PollOptionRow], manifest: Manifest) -> ReportPoll:
    first = options[0]
    found = manifest.find_question(first.poll_id)
    if found is None:
        raise ManifestMissing([f"{first.lesson_id} (poll {first.poll_id})"])
    _, question = found
    counts = dict.fromkeys(question.options, 0)
    counts |= {o.option: o.response_count for o in options}
    correct = [o.option for o in options if o.is_correct]
    correct_option = correct[0] if correct else question.correct_option
    answered = first.answers_received
    if answered is None:
        answered = sum(counts.values())

    explained = misconception = remediation = None
    if first.final_action == "explain":
        mid = first.misconception_id
        explained = next((opt for opt, m in question.known_wrong.items() if m == mid), None)
        known = manifest.misconceptions.get(mid) if mid else None
        misconception = known.description if known else None
        remediation = first.remediation_text
        if remediation is None and first.remediation_id in manifest.remediations:
            remediation = manifest.remediations[first.remediation_id].text

    return ReportPoll(
        poll_id=first.poll_id,
        lesson_id=first.lesson_id,
        segment_id=first.segment_id,
        decision_id=first.decision_id,
        question=question.text,
        options=dict(question.options),
        correct_option=correct_option,
        option_counts=dict(sorted(counts.items())),
        answers_received=answered,
        connected_students=first.connected_students,
        correct_pct=pct(counts.get(correct_option, 0), answered),
        action=first.final_action,
        explained_option=explained,
        misconception=misconception,
        remediation_text=remediation,
    )


def build_report(
    session_id: str,
    rows: ReportRows,
    lessons: dict[str, LessonInfo | None],
    generated_at: str,
) -> Report:
    """The report without its summary (status `skipped` until `report/summary.py` runs).

    `lessons` maps each lesson id of the session to its title and manifest, or None
    when this service has no manifest for it."""
    if not rows.sessions:
        raise SessionNotFound(session_id)
    lesson_ids = sorted({s.lesson_id for s in rows.sessions})
    missing = [lid for lid in lesson_ids if lessons.get(lid) is None]
    if missing:
        raise ManifestMissing(missing)

    by_decision: dict[str, list[PollOptionRow]] = {}
    for option in rows.poll_options:
        by_decision.setdefault(option.decision_id, []).append(option)
    polls = []
    for options in by_decision.values():
        info = lessons.get(options[0].lesson_id)
        if info is None:
            raise ManifestMissing([options[0].lesson_id])
        polls.append(build_poll(options, info.manifest))
    orders = {lid: poll_order(lessons[lid].manifest) for lid in lesson_ids}
    polls.sort(
        key=lambda p: (p.lesson_id, orders.get(p.lesson_id, {}).get(p.poll_id, 10**6), p.poll_id)
    )

    questions = [
        ReportQuestion(
            decision_id=q.decision_id,
            lesson_id=q.lesson_id,
            segment_id=q.segment_id,
            anonymous_learner_id=q.anonymous_learner_id,
            question_text=q.question_text,
            submitted_at=q.submitted_at,
            action=q.final_action,
            answer_text=q.answer_text,
            citations=q.citations,
            escalation_reason=q.escalation_reason,
        )
        for q in sorted(rows.questions, key=lambda q: (q.submitted_at or "", q.decision_id))
    ]

    s = rows.sessions
    scored = [p.correct_pct for p in polls if p.correct_pct is not None]
    totals = ReportTotals(
        question_count=sum(r.question_count for r in s),
        answered_count=sum(r.answered_count for r in s),
        escalated_count=sum(r.escalated_count for r in s),
        poll_count=sum(r.poll_count for r in s),
        explain_count=sum(r.explain_count for r in s),
        avg_correct_pct=round(sum(scored) / len(scored), 4) if scored else None,
    )
    exported = [r.exported_at for r in s if r.exported_at]
    return Report(
        session_id=session_id,
        generated_at=generated_at,
        exported_at=max(exported) if exported else None,
        lessons=[ReportLesson(lesson_id=lid, title=lessons[lid].title) for lid in lesson_ids],
        totals=totals,
        polls=polls,
        questions=questions,
        summary=ReportSummary(status="skipped"),
    )
