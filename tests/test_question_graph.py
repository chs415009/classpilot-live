import time

import pytest

from classpilot.adapters.llm import MockLLM
from classpilot.adapters.retrieval import MockRetriever, RetrievalError
from classpilot.contracts.trace import LLMCallRecord, NodeRecord
from classpilot.live.question_graph import (
    MIN_GUARDIAN_SECONDS,
    Deps,
    guardian_timeout,
    run_question,
)
from classpilot.runner import run_eval, run_guardian_eval, run_scenario, scenario_files

KAFKA = "How does the Bronze layer handle streaming data from Kafka?"
REF = "What does ref() do in a dbt model?"
ALL_NODES = ["retrieval", "analyst", "responder", "guardian", "validator"]


def test_question_answer_has_citations_and_trace(deps, make_question):
    out = run_question(make_question("Why do we keep raw data in Bronze if it has errors?"), deps)
    assert out.decision.action == "answer"
    assert out.decision.citations == ["chunk-01"]
    assert out.decision.escalation_reason is None
    assert out.nodes_run == ALL_NODES
    assert out.llm_calls == 3
    assert "chunk-01" in out.retrieved_chunk_ids
    assert {"analyst", "retrieval", "responder", "guardian", "total"} <= out.latency_ms.keys()


def test_guardian_sees_every_retrieved_chunk_cited_first(settings, content, make_question):
    class Recording(MockLLM):
        def complete(self, task, inputs):
            if task == "guardian":
                self.guardian_inputs = inputs
            return super().complete(task, inputs)

    llm = Recording()
    deps = Deps(settings, content, llm, MockRetriever(content.chunks))
    out = run_question(make_question("Why do we keep raw data in Bronze if it has errors?"), deps)
    shown = [c["chunk_id"] for c in llm.guardian_inputs["cited_chunks"]]
    assert shown[0] == out.decision.citations[0]
    assert sorted(shown) == sorted(out.retrieved_chunk_ids) and len(shown) > 1


def test_out_of_scope_question_stops_at_the_analyst(deps, make_question):
    question = make_question("What time is the midterm exam next week?")
    out = run_question(question, deps)
    assert out.decision.escalation_reason == "out_of_scope"
    assert out.llm_calls == 1
    # Stage 12: retrieval runs first so the Analyst sees the lesson material.
    assert out.nodes_run == ["retrieval", "analyst", "validator"]
    assert out.retrieved_chunk_ids


def test_details_keep_raw_node_outputs(deps, make_question):
    details: dict = {}
    run_question(make_question(KAFKA), deps, details)
    assert details["analyst"]["category"] == "in_scope"
    assert "answer_text" in details["responder"]
    assert details["guardian"]["verdict"] == "fail"
    assert details["llm_errors"] == []


def test_skips_guardian_when_escalation_is_certain(deps, make_question):
    # Mock responder gives low confidence for an uncovered question.
    out = run_question(
        make_question("How does dbt handle snapshots for slowly changing dimensions?"), deps
    )
    assert out.decision.action == "escalate"
    assert out.nodes_run == ["retrieval", "analyst", "responder", "validator"]


def test_guardian_catches_what_self_check_misses(deps, make_question):
    out = run_question(make_question(KAFKA), deps)
    assert out.decision.escalation_reason == "unsupported"
    assert "guardian" in out.nodes_run


def test_retrieval_is_filtered_by_lesson(deps, make_question):
    text = "What do dbt snapshots record over time?"
    own = run_question(make_question(text), deps)
    other = run_question(make_question(text, lesson_id="lesson-dbt-advanced"), deps)
    assert "adv-chunk-01" not in own.retrieved_chunk_ids
    assert own.decision.action == "escalate"
    assert other.retrieved_chunk_ids == ["adv-chunk-01"]
    assert other.decision.action == "answer" and other.decision.citations == ["adv-chunk-01"]


@pytest.mark.parametrize("task", ["analyst", "responder", "guardian"])
def test_any_llm_error_escalates(settings, content, make_question, task):
    deps = Deps(settings, content, MockLLM(errors={task: "down"}), MockRetriever(content.chunks))
    out = run_question(make_question(REF), deps)
    assert out.decision.action == "escalate"
    assert out.decision.escalation_reason == "llm_error"


def test_retrieval_error_escalates_without_responder(settings, content, make_question):
    class DownRetriever:
        def search(self, query, top_k, lesson_id):
            raise RetrievalError("search down")

    deps = Deps(settings, content, MockLLM(), DownRetriever())
    out = run_question(make_question(REF), deps)
    assert out.decision.escalation_reason == "llm_error"
    assert out.llm_calls == 0  # retrieval runs first; nothing after it
    assert out.nodes_run == ["retrieval", "validator"]
    statuses = {n.node_name: n.status for n in out.of_type(NodeRecord)}
    assert statuses["retrieval"] == "fail" and statuses["analyst"] == "skip"
    assert out.run.deciding_node == "retrieval"


def test_bad_llm_output_escalates(settings, content, make_question):
    deps = Deps(settings, content, MockLLM(bad_output={"responder"}), MockRetriever(content.chunks))
    out = run_question(make_question(REF), deps)
    assert out.decision.escalation_reason == "llm_error"
    assert "guardian" not in out.nodes_run


# ---------- scenarios, eval, trace file ----------


@pytest.mark.parametrize("path", scenario_files(), ids=lambda p: p.name)
def test_scenarios_match_expected(path):
    assert run_scenario(path, trace_path=None)["matches_expected"]


def test_eval_runs_every_question():
    result = run_eval()
    summary = result["summary"]
    assert summary["questions"] == len(result["rows"]) > 0
    assert summary["unsupported_let_through"] == 0


def test_guardian_eval_runs_every_case():
    result = run_guardian_eval()
    assert result["summary"]["cases"] == len(result["rows"]) > 0
    assert result["summary"]["errors"] == []
    assert all(r["verdict"] in {"pass", "fail"} for r in result["rows"])


# ---------- Stage 12: Guardian timeout and the per-question deadline ----------


def test_guardian_timeout_is_capped_by_the_deadline():
    now = time.perf_counter()
    assert guardian_timeout(15, 30, now) == pytest.approx(15, abs=0.1)
    assert guardian_timeout(15, 30, now - 22) == pytest.approx(8, abs=0.1)
    assert guardian_timeout(15, 30, now - 40) == MIN_GUARDIAN_SECONDS


def test_slow_guardian_escalates_within_its_own_timeout(content, make_question):
    from classpilot.settings import load_settings

    settings = load_settings(
        overrides={
            "llm": {"compiled_program": None, "timeout_seconds": 5},
            "question": {"guardian_timeout_seconds": 0.3, "deadline_seconds": 30},
        }
    )
    deps = Deps(settings, content, MockLLM(delays={"guardian": 1.5}), MockRetriever(content.chunks))
    start = time.perf_counter()
    out = run_question(make_question(REF), deps)
    assert out.decision.escalation_reason == "llm_error"
    assert out.run.deciding_node == "guardian"
    assert time.perf_counter() - start < 1.4  # did not wait for the slow Guardian


def test_guardian_gets_only_what_is_left_of_the_deadline(content, make_question):
    from classpilot.settings import load_settings

    settings = load_settings(
        overrides={
            "llm": {"compiled_program": None, "timeout_seconds": 5},
            "question": {"guardian_timeout_seconds": 15, "deadline_seconds": 1.5},
        }
    )
    llm = MockLLM(delays={"responder": 0.4, "guardian": 3})
    deps = Deps(settings, content, llm, MockRetriever(content.chunks))
    start = time.perf_counter()
    out = run_question(make_question(REF), deps)
    assert out.decision.escalation_reason == "llm_error"
    assert out.run.deciding_node == "guardian"
    assert time.perf_counter() - start < 2.0  # about the 1.5 s deadline, not 3 s


# ---------- Stage 12: one repeat after a malformed reply ----------


def test_malformed_guardian_reply_is_asked_again(settings, content, make_question):
    deps = Deps(
        settings, content, MockLLM(malformed={"guardian": 1}), MockRetriever(content.chunks)
    )
    out = run_question(make_question(REF), deps)
    assert out.decision.action == "answer"
    assert out.llm_calls == 4  # analyst, responder, guardian twice
    calls = {c.node_name: c for c in out.of_type(LLMCallRecord)}
    assert (calls["guardian"].retry_count, calls["guardian"].error_count) == (1, 1)
    nodes = {n.node_name: n for n in out.of_type(NodeRecord)}
    assert nodes["guardian"].llm_call_count == 2


def test_second_malformed_reply_escalates(settings, content, make_question):
    deps = Deps(settings, content, MockLLM(malformed={"analyst": 2}), MockRetriever(content.chunks))
    out = run_question(make_question(REF), deps)
    assert out.decision.escalation_reason == "llm_error"
    assert out.run.deciding_node == "analyst" and out.llm_calls == 2


def test_no_repeat_when_too_little_of_the_deadline_is_left(content, make_question):
    from classpilot.settings import load_settings

    settings = load_settings(
        overrides={
            "llm": {"compiled_program": None},
            "question": {"deadline_seconds": 30, "min_retry_seconds": 60},
        }
    )
    deps = Deps(
        settings, content, MockLLM(malformed={"guardian": 1}), MockRetriever(content.chunks)
    )
    out = run_question(make_question(REF), deps)
    assert out.decision.escalation_reason == "llm_error"
    assert out.llm_calls == 3


def test_call_node_never_repeats_a_timeout():
    from classpilot.nodes import RetryPolicy, call_node

    policy = RetryPolicy(max_retries=1, min_seconds=0, seconds_left=lambda: 30)
    result = call_node(MockLLM(delays={"analyst": 0.5}), "analyst", {}, 0.1, policy)
    assert result.error and "timed out" in result.error and result.retries == 0


# ---------- Stage 13: one repair after a Guardian fail (off by default) ----------


class RepairLLM(MockLLM):
    """The mock, but a repaired answer (the Responder told about its unsupported claims)
    is grounded, and the Guardian passes it."""

    def __init__(self, second_guardian_passes=True, claim_from_chunk=True, **kw):
        super().__init__(**kw)
        self.second_guardian_passes = second_guardian_passes
        self.claim_from_chunk = claim_from_chunk  # False: a claim no chunk has the words of
        self.tasks: list[str] = []
        self.repair_inputs: dict | None = None

    def complete(self, task, inputs):
        self.tasks.append(task)
        if task == "responder" and "Your earlier answer" in inputs["question_text"]:
            self.repair_inputs = inputs
            cid = inputs["chunks"][0]["chunk_id"]
            return {
                "answer_text": "Repaired.",
                "citations": [cid],
                "confidence": 0.9,
                "grounded": True,
            }
        if task == "guardian" and inputs["answer_text"] == "Repaired.":
            chunk = inputs["cited_chunks"][0]
            cid, ok = chunk["chunk_id"], self.second_guardian_passes
            words = " ".join(chunk["text"].split()[:8])
            claim = words if self.claim_from_chunk else "Quantum entanglement powers dbt models."
            return {
                "claims": [{"claim": claim, "chunk_id": cid if ok else None}],
                "verdict": "pass" if ok else "fail",
                "reason": "r",
            }
        return super().complete(task, inputs)


def repair_settings(**question):
    from classpilot.settings import QuestionSettings, Settings

    return Settings(question=QuestionSettings(guardian_repair=True, **question))


def test_repair_is_off_by_default(deps, make_question):
    out = run_question(make_question(KAFKA), deps)
    assert out.decision.escalation_reason == "unsupported" and out.run.llm_call_count == 3


def test_repair_after_guardian_fail_answers_with_the_new_pair(content, make_question):
    llm = RepairLLM()
    deps = Deps(repair_settings(), content, llm, MockRetriever(content.chunks))
    details: dict = {}
    out = run_question(make_question(KAFKA), deps, details)
    assert out.decision.action == "answer" and out.decision.answer_text == "Repaired."
    assert llm.tasks == ["analyst", "responder", "guardian", "responder", "guardian"]
    assert out.run.llm_call_count == 5 and details["repairs"] == {"responder": 1, "guardian": 1}
    assert KAFKA in llm.repair_inputs["question_text"]
    assert "do not mention chunks" in llm.repair_inputs["question_text"]
    nodes = {n.node_name: n for n in out.of_type(NodeRecord)}
    assert nodes["responder"].llm_call_count == 2 and nodes["guardian"].llm_call_count == 2
    assert [n.node_name for n in out.of_type(NodeRecord)] == ALL_NODES  # trace shape kept
    calls = {c.node_name: c for c in out.of_type(LLMCallRecord)}
    assert calls["guardian"].error_count == 0


def test_repair_that_fails_the_guardian_again_escalates(content, make_question):
    llm = RepairLLM(second_guardian_passes=False)
    deps = Deps(repair_settings(), content, llm, MockRetriever(content.chunks))
    out = run_question(make_question(KAFKA), deps)
    assert out.decision.escalation_reason == "unsupported" and out.run.llm_call_count == 5


def test_no_repair_when_too_little_of_the_deadline_is_left(content, make_question):
    llm = RepairLLM()
    deps = Deps(
        repair_settings(repair_min_seconds=999), content, llm, MockRetriever(content.chunks)
    )
    out = run_question(make_question(KAFKA), deps)
    assert out.decision.escalation_reason == "unsupported" and out.run.llm_call_count == 3


def test_no_repair_after_a_guardian_pass(content, make_question):
    llm = RepairLLM()
    deps = Deps(repair_settings(), content, llm, MockRetriever(content.chunks))
    out = run_question(make_question(REF), deps)
    assert out.decision.action == "answer" and out.run.llm_call_count == 3


def test_repaired_answer_whose_claims_are_not_in_the_chunks_escalates(content, make_question):
    llm = RepairLLM(claim_from_chunk=False)  # the second Guardian "passes" an invented claim
    deps = Deps(repair_settings(), content, llm, MockRetriever(content.chunks))
    out = run_question(make_question(KAFKA), deps)
    assert out.decision.escalation_reason == "unsupported" and out.run.llm_call_count == 5
    gate_off = Deps(
        repair_settings(repair_min_word_share=None),
        content,
        RepairLLM(claim_from_chunk=False),
        MockRetriever(content.chunks),
    )
    assert run_question(make_question(KAFKA), gate_off).decision.action == "answer"


def test_claims_in_chunks_gate():
    from classpilot import rules

    raw = {
        "claims": [{"claim": "Bronze keeps raw data unchanged", "chunk_id": "c"}],
        "verdict": "pass",
        "reason": "r",
    }
    assert rules.claims_in_chunks(raw, ["The Bronze layer keeps raw data unchanged."], 0.5)
    assert not rules.claims_in_chunks(raw, ["Silver tables hold cleaned rows."], 0.5)
    assert rules.claims_in_chunks(raw, [], None)
    assert not rules.claims_in_chunks(None, ["x"], 0.5)
