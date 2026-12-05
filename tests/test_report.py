"""Post-class report: rows -> report (code), the summary checks, the Snowflake source with a
fake connection, the DSPy writer with a fake engine, and the service endpoint (mock)."""

import json
from datetime import datetime

import dspy
import pytest
from test_agents import FakeEngine, chat_reply
from test_service import evidence, make_client, processed, question

from classpilot.adapters.llm import LLMError
from classpilot.adapters.report_source import (
    LocalReportSource,
    ReportSourceError,
    SnowflakeReportSource,
)
from classpilot.agents.report_program import DSPyReportWriter
from classpilot.contracts.report import Report, ReportRows, SessionRow
from classpilot.report.summary import TASK, MockReportWriter, check_summary, write_summary

S = "session-1"


def mock_class(tmp_path, **overrides):
    """A prepped fixture lesson with one answered and one escalated question, one
    explained poll, and a second session that must not show up in the report."""
    client = make_client(tmp_path, **overrides)
    processed(client)
    client.post("/questions", json=question("Why does bronze keep raw data?"))
    client.post("/questions", json=question("When is the parking office open?", event_id="evt-2"))
    client.post("/polls/result", json=evidence({"A": 15, "B": 3, "C": 1, "D": 1}))
    client.post("/polls/result", json=evidence({"A": 1, "B": 19}, session="session-2"))
    return client


# ---------- service endpoint (mock backend: local source, mock writer) ----------


def test_report_from_a_mock_class(tmp_path):
    client = mock_class(tmp_path)
    manifest = client.get("/lessons/l1/manifest").json()
    q01 = manifest["segments"][0]["questions"]["q-01"]

    response = client.get(f"/sessions/{S}/report")
    assert response.status_code == 200, response.text
    report = Report.model_validate(response.json())
    assert report.session_id == S and [x.lesson_id for x in report.lessons] == ["l1"]
    t = report.totals
    assert (t.question_count, t.answered_count, t.escalated_count) == (2, 1, 1)
    assert (t.poll_count, t.explain_count) == (1, 1)

    [poll] = report.polls
    assert poll.question == q01["text"] and poll.options == q01["options"]
    assert poll.correct_option == "B" and poll.option_counts == {"A": 15, "B": 3, "C": 1, "D": 1}
    assert poll.answers_received == 20 and poll.correct_pct == 0.15 == t.avg_correct_pct
    assert poll.action == "explain" and poll.explained_option == "A"
    mid = q01["known_wrong"]["A"]
    assert poll.misconception == manifest["misconceptions"][mid]["description"]
    assert poll.remediation_text

    actions = {q.question_text: q.action for q in report.questions}
    assert actions == {
        "Why does bronze keep raw data?": "answer",
        "When is the parking office open?": "escalate",
    }
    escalated = next(q for q in report.questions if q.action == "escalate")
    assert escalated.escalation_reason == "out_of_scope" and escalated.answer_text is None
    assert all(q.anonymous_learner_id == "learner-1" for q in report.questions)

    s = report.summary
    assert s.status == "ok" and s.overview and s.model == "mock"
    assert [m.poll_ids for m in s.misconceptions] == [["q-01"]]
    assert [f.decision_ids for f in s.follow_up] == [[escalated.decision_id]]


def test_report_is_saved_and_refresh_builds_it_again(tmp_path):
    calls = []

    class CountingWriter(MockReportWriter):
        def complete(self, task, inputs):
            calls.append(task)
            return super().complete(task, inputs)

    client = mock_class(tmp_path, report_writer=CountingWriter)
    first = client.get(f"/sessions/{S}/report").json()
    assert client.get(f"/sessions/{S}/report").json() == first
    assert len(calls) == 1
    assert (tmp_path / "reports" / "mock" / f"{S}.json").is_file()
    client.get(f"/sessions/{S}/report", params={"refresh": "true"})
    assert len(calls) == 2


def test_failed_summary_still_returns_the_report_and_is_not_saved(tmp_path):
    class BrokenWriter:
        def complete(self, task, inputs):
            raise LLMError("timeout")

    client = mock_class(tmp_path, report_writer=BrokenWriter)
    body = client.get(f"/sessions/{S}/report").json()
    assert body["summary"] == {
        "status": "failed",
        "overview": None,
        "misconceptions": [],
        "follow_up": [],
        "model": "mock",
    }
    assert body["totals"]["poll_count"] == 1 and len(body["questions"]) == 2
    assert not (tmp_path / "reports" / "mock" / f"{S}.json").exists()


def test_saved_report_is_per_backend(tmp_path):
    client = mock_class(tmp_path)
    client.get(f"/sessions/{S}/report")
    ctx = client.app.state.ctx
    cortex = ctx.settings.model_copy(update={"backend": "cortex"})
    assert ctx.report_path(S) == tmp_path / "reports" / "mock" / f"{S}.json"
    assert ctx.report_path(S) != type(ctx)(cortex, tmp_path, ctx.backends).report_path(S)


def test_unknown_session_is_404(tmp_path):
    client = make_client(tmp_path)
    assert client.get("/sessions/nobody/report").status_code == 404


def test_lesson_without_a_manifest_is_409(tmp_path):
    class Source:
        def rows(self, session_id):
            row = SessionRow(session_id=session_id, lesson_id="not-here", question_count=1)
            return ReportRows(sessions=[row], questions=[], poll_options=[])

    client = make_client(tmp_path, report_source=Source)
    response = client.get(f"/sessions/{S}/report")
    assert response.status_code == 409 and "not-here" in response.json()["detail"]


def test_source_error_is_502_without_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOWFLAKE_ACCOUNT", "fakeorg-fakeacct42")

    class Source:
        def rows(self, session_id):
            raise ReportSourceError("fakeorg-fakeacct42: insufficient privileges")

    client = make_client(tmp_path, report_source=Source)
    response = client.get(f"/sessions/{S}/report")
    assert response.status_code == 502
    assert "fakeorg-fakeacct42" not in response.text


# ---------- local source ----------


def test_local_source_matches_the_pipeline_view_grain(tmp_path):
    mock_class(tmp_path)
    rows = LocalReportSource(tmp_path / "traces.jsonl", tmp_path / "decision_log.jsonl").rows(S)
    assert [(r.lesson_id, r.question_count, r.poll_count) for r in rows.sessions] == [("l1", 2, 1)]
    assert len(rows.questions) == 2
    assert sorted(o.option for o in rows.poll_options) == ["A", "B", "C", "D"]
    assert {o.session_id for o in rows.poll_options} == {S}
    assert LocalReportSource(tmp_path / "none", tmp_path / "none").rows(S).sessions == []


# ---------- summary checks ----------


def built_report(tmp_path) -> Report:
    client = mock_class(tmp_path)
    return Report.model_validate(client.get(f"/sessions/{S}/report").json())


def test_summary_keeps_only_known_ids_and_caps_lengths(tmp_path):
    report = built_report(tmp_path)
    escalated = next(q.decision_id for q in report.questions if q.action == "escalate")
    answered = next(q.decision_id for q in report.questions if q.action == "answer")
    from classpilot.report.summary import summary_inputs

    raw = {
        "overview": "  Good   session. " + "x" * 2000,
        "misconceptions": [
            {"text": "About q-01", "poll_ids": ["q-01", "q-99"]},
            {"text": "Invented poll", "poll_ids": ["q-99"]},
            "not an object",
        ],
        "follow_up": [
            {"text": "An answered question is not a follow-up", "decision_ids": [answered]},
            {"text": "Parking", "decision_ids": [escalated, escalated]},
            {"text": "", "decision_ids": [escalated]},
        ],
    }
    s = check_summary(raw, summary_inputs(report), "m")
    assert s.status == "ok" and s.overview.startswith("Good session.") and len(s.overview) <= 1200
    assert [(m.text, m.poll_ids) for m in s.misconceptions] == [("About q-01", ["q-01"])]
    assert [(f.text, f.decision_ids) for f in s.follow_up] == [("Parking", [escalated])]
    assert check_summary({"overview": "  "}, summary_inputs(report), "m").status == "failed"


def test_summary_is_skipped_without_polls_or_questions(tmp_path):
    report = built_report(tmp_path).model_copy(update={"polls": [], "questions": []})

    class NeverCalled:
        def complete(self, task, inputs):
            raise AssertionError("no LLM call expected")

    assert write_summary(report, NeverCalled(), 5, "m").status == "skipped"


# ---------- Snowflake source with a fake connection ----------


class FakeCursor:
    def __init__(self, results, log):
        self.results, self.log = results, log

    def execute(self, sql, params):
        self.log.append((sql, params))
        for view, rows in self.results.items():
            if view in sql:
                self._rows = rows
                return self
        raise RuntimeError(f"no such view in {sql}")

    def fetchall(self):
        return self._rows

    def close(self):
        pass


class FakeConnection:
    def __init__(self, results):
        self.results, self.log = results, []

    def cursor(self):
        return FakeCursor(self.results, self.log)


VIEWS = {"session_summary": "V_S", "questions": "V_Q", "poll_results": "V_P"}


def test_snowflake_source_reads_the_views_by_session():
    ts = datetime(2026, 12, 4, 18, 31, 5)
    conn = FakeConnection(
        {
            "REPORT.V_S": [(S, "l1", ts, 1, 1, 0, 1, 0, 1)],
            "REPORT.V_Q": [
                (S, "dec-1", "l1", "seg-01", "learner-1", "Why?", ts, "answer", "Because.")
                + ('[\n  "c-1"\n]', None)
            ],
            "REPORT.V_P": [
                (S, "dec-2", "l1", "seg-01", "q-01", "A", 3, False, 24, 5, "reveal")
                + (None, None, None),
                (S, "dec-2", "l1", "seg-01", "q-01", "B", 2, True, 24, 5, "reveal")
                + (None, None, None),
            ],
        }
    )
    rows = SnowflakeReportSource(conn, "REPORT", VIEWS).rows(S)
    assert rows.sessions[0].exported_at == "2026-12-04T18:31:05Z"
    assert rows.questions[0].submitted_at == "2026-12-04T18:31:05Z"
    assert rows.questions[0].citations == ["c-1"]
    assert [o.option for o in rows.poll_options] == ["A", "B"]
    assert all(params == (S,) for _, params in conn.log)
    assert all(sql.startswith("SELECT ") for sql, _ in conn.log)


def test_snowflake_source_errors_and_names():
    with pytest.raises(ReportSourceError):
        SnowflakeReportSource(FakeConnection({}), "REPORT", VIEWS).rows(S)
    with pytest.raises(ValueError):
        SnowflakeReportSource(FakeConnection({}), "REPORT; DROP", VIEWS)


# ---------- DSPy writer with a fake engine ----------


def test_dspy_writer_reply_passes_the_checks(tmp_path):
    report = built_report(tmp_path)
    escalated = next(q.decision_id for q in report.questions if q.action == "escalate")
    reply = chat_reply(
        overview="One poll ran and most students chose the wrong option.",
        misconceptions=[{"text": "Students mix up the layers.", "poll_ids": ["q-01"]}],
        follow_up=[{"text": "A logistics question.", "decision_ids": [escalated]}],
    )
    engine = FakeEngine(reply)
    writer = DSPyReportWriter(dspy.LM("fake-model", engine=engine, cache=False, num_retries=0))
    s = write_summary(report, writer, 5, "fake-model")
    assert s.status == "ok" and len(engine.requests) == 1
    assert s.misconceptions[0].poll_ids == ["q-01"] and s.follow_up[0].decision_ids == [escalated]
    prompt = json.dumps([m.text for m in engine.requests[0].messages])
    assert "parking office" in prompt


def test_dspy_writer_malformed_reply_fails_safely(tmp_path):
    report = built_report(tmp_path)
    writer = DSPyReportWriter(
        dspy.LM("fake-model", engine=FakeEngine("no fields"), cache=False, num_retries=0)
    )
    assert write_summary(report, writer, 5, "fake-model").status == "failed"
    with pytest.raises(KeyError):
        writer.complete("analyst", {})
    assert TASK == "report_summary"
