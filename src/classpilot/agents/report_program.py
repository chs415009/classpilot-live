"""The report summary writer as a DSPy module behind the `LLMClient` interface.

Not part of the compiled live or prep programs: one uncompiled `dspy.Predict`. Its
reply is checked by `report/summary.py` (known ids only, length caps).
"""

import json

import dspy
from dspy.utils.exceptions import AdapterParseError
from pydantic import BaseModel

from classpilot.adapters.llm import MalformedReplyError
from classpilot.agents.program import RulesFirstChatAdapter
from classpilot.report.summary import TASK


class MisconceptionOut(BaseModel):
    text: str
    poll_ids: list[str]


class FollowUpOut(BaseModel):
    text: str
    decision_ids: list[str]


class ReportSummarySignature(dspy.Signature):
    """You write short notes for a professor who missed their own class session; an AI
    ran it. Describe ONLY the data below, in plain English for the professor. Do not
    add numbers, facts, or judgments about students that the data does not show, and
    do not give teaching advice beyond what the data suggests.
    - overview: 2-4 sentences on how the session went: polls, how well students
      answered, how many questions were asked, answered, and saved for the professor.
    - misconceptions: one note per poll whose action is "explain" (many students chose
      one wrong option): what students seem to believe, from its misconception. Give
      that poll's id. An empty list if no poll was explained.
    - follow_up: the escalated questions, grouped by topic when several are about the
      same thing; what the professor may want to answer. Give the decision ids of the
      questions in each note. An empty list if nothing was escalated."""

    session: str = dspy.InputField(desc="lessons and session totals, as JSON")
    polls: str = dspy.InputField(desc="each poll with its results, as JSON")
    escalated: str = dspy.InputField(desc="each escalated question, as JSON")
    overview: str = dspy.OutputField()
    misconceptions: list[MisconceptionOut] = dspy.OutputField()
    follow_up: list[FollowUpOut] = dspy.OutputField()


def signature_inputs(inputs: dict) -> dict:
    dump = lambda value: json.dumps(value, ensure_ascii=False)  # noqa: E731
    return {
        "session": dump({"lessons": inputs["lessons"], "totals": inputs["totals"]}),
        "polls": dump(inputs["polls"]),
        "escalated": dump(inputs["escalated"]),
    }


class DSPyReportWriter:
    def __init__(self, lm: dspy.LM, adapter: dspy.Adapter | None = None):
        self.lm = lm
        self.adapter = adapter or RulesFirstChatAdapter(use_json_adapter_fallback=False)
        self.module = dspy.Predict(ReportSummarySignature)

    def complete(self, task: str, inputs: dict) -> dict:
        if task != TASK:
            raise KeyError(task)
        with dspy.context(lm=self.lm, adapter=self.adapter):
            try:
                prediction = self.module(**signature_inputs(inputs))
            except AdapterParseError as exc:
                raise MalformedReplyError(f"{task}: malformed reply: {exc}") from exc
        return {
            "overview": prediction.overview,
            "misconceptions": [m.model_dump() for m in prediction.misconceptions or []],
            "follow_up": [f.model_dump() for f in prediction.follow_up or []],
        }


def cortex_report_writer(settings) -> DSPyReportWriter:
    from classpilot.adapters.cortex_engine import make_report_lm

    return DSPyReportWriter(make_report_lm(settings))
